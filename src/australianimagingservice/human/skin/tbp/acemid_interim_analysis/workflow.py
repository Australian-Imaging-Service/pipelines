"""Top-level workflows of the ACEMID interim analysis.

``PhotodamageAnalysis`` runs on one participant::

    FindBaselineCapture -> ListRawImages -> ConvertRawImage* -> TileImage* -> QcTiles*
        -> CollateTiles -> MakeDualStreamTiles -> PredictPhotodamage
        -> AggregatePatientSeverity
                       \\-> AvatarVisualisation (optional)

    (* = one node per photo, run in parallel)

``InterimAnalysis`` runs ``LesionExtraction`` and, in parallel over participants,
``PhotodamageAnalysis`` on the whole cleansed export, then combines the predictions of
all participants.
"""

import logging
from pathlib import Path

from fileformats.application import Json
from fileformats.generic import Directory, File
from fileformats.image import Gif, Png
from fileformats.text import Csv
from pydra.compose import python, workflow

from .avatar import AvatarVisualisation
from .inference import (
    AggregatePatientSeverity,
    ConcatenateCsvs,
    MakeDualStreamTiles,
    PredictPhotodamage,
)
from .lesions import LesionExtraction
from .tiling import (
    CANON_RAW_EXTS,
    DEFAULT_REJECTED_TILES,
    MIN_BASELINE_RAW_FILES,
    MIN_SKIN_PROPORTION,
    TilePreparation,
)

logger = logging.getLogger(__name__)


@workflow.define(
    outputs=[
        "tiles_dir",
        "qc_report",
        "per_tile",
        "per_patient",
        "sundamage_panel",
        "sundamage_turntable",
        "raw_turntable",
        "sundamage_avatar",
    ]
)  # type: ignore[misc]
def PhotodamageAnalysis(
    participant_dir: Directory,
    checkpoint: File,
    converter_v1: File,
    converter_v2: File,
    model_config: Json | None = None,
    use_wine: bool = False,
    make_avatar: bool = False,
    min_raw_files: int = MIN_BASELINE_RAW_FILES,
    min_skin_proportion: float = MIN_SKIN_PROPORTION,
    rejected_tiles: list[str] = list(DEFAULT_REJECTED_TILES),
    batch_size: int = 128,
    num_workers: int = 4,
    gpu: int = 0,
    n_frames: int = 48,
) -> tuple[Directory, Csv, Csv, Csv, Png | None, Gif | None, Gif | None, File | None]:
    """Predict the photodamage of one participant from their baseline capture.

    Parameters
    ----------
    participant_dir
        The participant's folder of the cleansed export
    checkpoint
        The photodamage model weights (``best.pt``)
    converter_v1, converter_v2
        Paths to the WB360 raw converters, ``convertCR2.exe`` and ``WbRawToPng.exe``
    model_config
        The model's ``config.json``, if not next to the checkpoint
    use_wine
        Run the raw converters with wine (needed off Windows)
    make_avatar
        Also paint the predictions onto the 3D avatar, which needs the ``.tom`` mesh,
        ``calib/*.sfcm`` and ``*B.jpg`` photos in the baseline capture folder
    min_raw_files
        The minimum number of Canon raw files in the baseline capture folder
    min_skin_proportion
        Tiles with a lower proportion of skin pixels are rejected
    rejected_tiles
        ``<camera>_<tile>`` of tiles that are always rejected
    batch_size, num_workers, gpu
        Inference settings
    n_frames
        Frames in each turntable GIF

    Returns
    -------
    tiles_dir
        The tiles that passed QC, with those that failed in ``QC_FAIL/``
    qc_report
        The QC result of each tile
    per_tile
        The predictions for each tile
    per_patient
        The participant's summary severity and pigmentation scores
    sundamage_panel, sundamage_turntable, raw_turntable, sundamage_avatar
        The report panel, GIFs and severity-coloured mesh, if ``make_avatar`` is set
    """
    tiles = workflow.add(
        TilePreparation(
            participant_dir=participant_dir,
            converter_v1=converter_v1,
            converter_v2=converter_v2,
            use_wine=use_wine,
            min_raw_files=min_raw_files,
            min_skin_proportion=min_skin_proportion,
            rejected_tiles=rejected_tiles,
        ),
        name="tiles",
    )
    dual = workflow.add(
        MakeDualStreamTiles(tiles_dir=tiles.tiles_dir), name="dual_stream"
    )
    predict = workflow.add(
        PredictPhotodamage(
            tiles_dir=dual.dual_stream_dir,
            checkpoint=checkpoint,
            model_config=model_config,
            batch_size=batch_size,
            num_workers=num_workers,
            gpu=gpu,
        ),
        name="predict",
    )
    aggregate = workflow.add(
        AggregatePatientSeverity(per_tile=predict.per_tile), name="aggregate"
    )
    if make_avatar:
        avatar = workflow.add(
            AvatarVisualisation(
                session_dir=tiles.capture_dir,
                predictions=predict.per_tile,
                n_frames=n_frames,
            ),
            name="avatar",
        )
        avatar_outputs = (
            avatar.sundamage_panel,
            avatar.sundamage_turntable,
            avatar.raw_turntable,
            avatar.sundamage_avatar,
        )
    else:
        avatar_outputs = (None, None, None, None)
    return (
        tiles.tiles_dir,
        tiles.qc_report,
        predict.per_tile,
        aggregate.per_patient,
        *avatar_outputs,
    )


@python.define(outputs={"participant_dirs": list[Directory]})  # type: ignore[misc]
def ListParticipants(
    export_dir: Directory,
    min_raw_files: int = MIN_BASELINE_RAW_FILES,
    max_participants: int | None = None,
) -> list[Directory]:
    """List the participant folders of the export that hold a baseline capture.

    Folders without a subfolder of at least ``min_raw_files`` Canon raw files are
    skipped, with a warning.

    Returns
    -------
    participant_dirs
        The participant folders, in alphabetical order
    """
    dirs = []
    for participant in sorted(p for p in Path(export_dir).iterdir() if p.is_dir()):
        if any(
            sum(1 for f in sub.iterdir() if f.suffix.lower() in CANON_RAW_EXTS)
            >= min_raw_files
            for sub in participant.iterdir()
            if sub.is_dir()
        ):
            dirs.append(Directory(participant))
        else:
            logger.warning("No imaging data found for participant %s", participant)
    if not dirs:
        raise FileNotFoundError(f"No participant in {export_dir} has imaging data")
    if max_participants is not None:
        dirs = dirs[:max_participants]
    return dirs


@workflow.define(
    outputs=["lesions", "per_participant_lesions", "per_tile", "per_patient"]
)  # type: ignore[misc]
def InterimAnalysis(
    export_dir: Directory,
    checkpoint: File,
    converter_v1: File,
    converter_v2: File,
    model_config: Json | None = None,
    use_wine: bool = False,
    make_avatar: bool = False,
    max_participants: int | None = None,
    min_json_size_mb: float = 1.0,
    min_raw_files: int = MIN_BASELINE_RAW_FILES,
    batch_size: int = 128,
    num_workers: int = 4,
    gpu: int = 0,
) -> tuple[Csv, Directory, Csv, Csv]:
    """Run the ACEMID interim analysis on a cleansed export.

    Parameters
    ----------
    export_dir
        Root of the cleansed export, holding a folder for each participant
    checkpoint
        The photodamage model weights (``best.pt``)
    converter_v1, converter_v2
        Paths to the WB360 raw converters, ``convertCR2.exe`` and ``WbRawToPng.exe``
    model_config
        The model's ``config.json``, if not next to the checkpoint
    use_wine
        Run the raw converters with wine (needed off Windows)
    make_avatar
        Also paint the predictions onto each participant's 3D avatar
    max_participants
        Only process the first N participants, to check a run quickly
    min_json_size_mb
        Lesion JSONs smaller than this (in MB) are taken not to hold lesion data
    min_raw_files
        The minimum number of Canon raw files in a baseline capture folder
    batch_size, num_workers, gpu
        Inference settings

    Returns
    -------
    lesions
        The baseline lesions of all participants
    per_participant_lesions
        Directory of the per-participant lesion tables
    per_tile
        The photodamage predictions for the tiles of all participants
    per_patient
        The severity and pigmentation scores of each participant
    """
    lesions = workflow.add(
        LesionExtraction(
            export_dir=export_dir,
            min_size_mb=min_json_size_mb,
            max_participants=max_participants,
        ),
        name="lesions",
    )
    participants = workflow.add(
        ListParticipants(
            export_dir=export_dir,
            min_raw_files=min_raw_files,
            max_participants=max_participants,
        ),
        name="participants",
    )
    photodamage = workflow.add(
        PhotodamageAnalysis(
            checkpoint=checkpoint,
            converter_v1=converter_v1,
            converter_v2=converter_v2,
            model_config=model_config,
            use_wine=use_wine,
            make_avatar=make_avatar,
            min_raw_files=min_raw_files,
            batch_size=batch_size,
            num_workers=num_workers,
            gpu=gpu,
        )
        .split(participant_dir=participants.participant_dirs)
        .combine("participant_dir"),
        name="photodamage",
    )
    per_tile = workflow.add(
        ConcatenateCsvs(
            in_files=photodamage.per_tile, filename="per_tile_predictions.csv"
        ),
        name="concatenate",
    )
    aggregate = workflow.add(
        AggregatePatientSeverity(per_tile=per_tile.out_file), name="aggregate"
    )
    return (
        lesions.combined,
        lesions.per_participant,
        per_tile.out_file,
        aggregate.per_patient,
    )


__all__ = ["PhotodamageAnalysis", "ListParticipants", "InterimAnalysis"]
