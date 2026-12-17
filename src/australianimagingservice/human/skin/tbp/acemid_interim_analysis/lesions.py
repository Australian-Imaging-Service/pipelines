"""Extract the lesions Vectra detected at each participant's baseline visit.

Ported from ``Script 1 - JSON Processing/interim_study_s1.py`` of the
ACEMID-Interim-Analysis repository, which was developed by the Frazer Institute, The
University of Queensland, Brisbane, Australia. If this software contributes to
published research, please acknowledge that institution.

The cleansed export is laid out as::

    <export_dir>/<participant>/<timestamp>/analysis/lesion_data_<X.Y.Z>.json
"""

import logging
import shutil
import typing as ty
from pathlib import Path

from fileformats.application import Json
from fileformats.generic import Directory
from fileformats.text import Csv
from pydra.compose import python, workflow

logger = logging.getLogger(__name__)

# Lesion JSONs of this version lack the columns needed and must be re-exported from
# the Vectra software
UNSUPPORTED_JSON_VERSION = "1.0.9"
REQUIRED_LESION_COLUMNS = ("nevi_confidence", "majorAxisMM")


def _version_key(version: str) -> tuple[int | str, ...]:
    """Sort key for 'X.Y.Z' versions, so that 1.0.10 sorts after 1.0.9"""
    return tuple(int(p) if p.isdigit() else p for p in version.split("."))


def _select_baseline_jsons(candidates: list[Path]) -> ty.Any:
    """Pick the newest JSON of each participant's baseline visit.

    ``candidates`` are ``<participant>/<timestamp>/analysis/lesion_data_<X.Y.Z>.json``
    paths. Returns a DataFrame with a row per participant: json_path, participant,
    timestamp, filename and json_version. The baseline visit is a participant's
    earliest timestamp, and of the JSONs exported for it the one with the highest
    version is taken.
    """
    import pandas as pd

    df = pd.DataFrame(
        [
            {
                "json_path": str(p),
                "participant": p.parent.parent.parent.name,
                "timestamp": p.parent.parent.name,
                "filename": p.stem,
                "json_version": p.stem.split("_")[-1],
            }
            for p in candidates
        ]
    )
    logger.info(
        "Found %d participants and %d valid JSON files across all visits",
        df["participant"].nunique(),
        len(df),
    )
    df["_version"] = df["json_version"].map(_version_key)
    return (
        df.sort_values(
            by=["participant", "timestamp", "_version"],
            ascending=[True, True, False],
        )
        .drop_duplicates(subset="participant", keep="first")
        .drop(columns="_version")
        .reset_index(drop=True)
    )


def _is_lesion_json(path: Path, min_size_mb: float) -> bool:
    return path.parent.name == "analysis" and path.stat().st_size > min_size_mb * 1e6


@python.define(
    outputs={
        "json_files": list[Json],
        "participants": list[str],
        "timestamps": list[str],
        "manifest": Csv,
    }
)  # type: ignore[misc]
def FindBaselineLesionJsons(
    export_dir: Directory,
    min_size_mb: float = 1.0,
    max_participants: int | None = None,
) -> tuple[list[Json], list[str], list[str], Csv]:
    """Find the newest lesion-data JSON of each participant's baseline visit.

    A JSON is a candidate if it sits at
    ``<export_dir>/<participant>/<timestamp>/analysis/``, its name starts with
    ``lesion_data`` and it is larger than ``min_size_mb``. The baseline visit is a
    participant's earliest timestamp, and of the JSONs exported for it the one with the
    highest version is taken.

    Parameters
    ----------
    export_dir
        Root of the cleansed export
    min_size_mb
        JSONs smaller than this (in MB) are taken not to hold lesion data
    max_participants
        Only return the first N participants (the original script's ``test_mode``,
        which used 3), to check a run quickly before processing everything

    Returns
    -------
    json_files
        The selected JSON of each participant
    participants
        The participant GUID of each selected JSON
    timestamps
        The baseline timestamp of each selected JSON
    manifest
        CSV listing every selected JSON with its participant, timestamp, filename and
        version (the original script's ``baseline_json_list.csv``). It lists all
        participants, even when ``max_participants`` is set
    """
    root = Path(export_dir)
    candidates = [
        p
        for p in root.glob("*/*/analysis/lesion_data*.json")
        if _is_lesion_json(p, min_size_mb)
    ]
    if not candidates:
        raise FileNotFoundError(f"No valid lesion-data JSON files found in {root}")
    baseline = _select_baseline_jsons(candidates)
    manifest = Path.cwd() / "baseline_json_list.csv"
    baseline.to_csv(manifest, index=False)

    if max_participants is not None:
        logger.warning(
            "Only processing the first %d of %d participants",
            max_participants,
            len(baseline),
        )
        baseline = baseline.head(max_participants)

    return (
        [Json(p) for p in baseline["json_path"]],
        list(baseline["participant"]),
        list(baseline["timestamp"]),
        Csv(manifest),
    )


@python.define(outputs={"json_file": Json, "participant": str, "timestamp": str})  # type: ignore[misc]
def FindSessionLesionJson(
    participant_dir: Directory, min_size_mb: float = 1.0
) -> tuple[Json, str, str]:
    """Find the newest lesion-data JSON of one participant's baseline visit.

    The session-level counterpart of FindBaselineLesionJsons. A JSON is a candidate if
    it sits at ``<participant_dir>/<timestamp>/analysis/``, its name starts with
    ``lesion_data`` and it is larger than ``min_size_mb``. The baseline visit is the
    earliest timestamp, and of the JSONs exported for it the one with the highest
    version is taken.

    Parameters
    ----------
    participant_dir
        The participant's folder of the export (e.g. a session's Vectra export)
    min_size_mb
        JSONs smaller than this (in MB) are taken not to hold lesion data

    Returns
    -------
    json_file
        The selected JSON
    participant
        The participant GUID (the name of ``participant_dir``)
    timestamp
        The baseline timestamp
    """
    root = Path(participant_dir)
    candidates = [
        p
        for p in root.glob("*/analysis/lesion_data*.json")
        if _is_lesion_json(p, min_size_mb)
    ]
    if not candidates:
        raise FileNotFoundError(f"No valid lesion-data JSON files found in {root}")
    row = _select_baseline_jsons(candidates).iloc[0]
    return Json(row["json_path"]), str(row["participant"]), str(row["timestamp"])


@python.define(outputs={"lesions": Csv | None})  # type: ignore[misc]
def ExtractLesions(
    json_file: Json, participant: str, timestamp: str, error_if_unusable: bool = False
) -> Csv | None:
    """Convert one lesion-data JSON into a table with one row per lesion.

    Image (``img*``) and ``boundary`` columns are dropped, and the source file,
    participant and timestamp are added to each row.

    Parameters
    ----------
    json_file
        A ``lesion_data_<X.Y.Z>.json`` file
    participant, timestamp
        Added to each row and used to name the table
    error_if_unusable
        Raise an error if the JSON can't be used, instead of logging a warning and
        returning None

    Returns
    -------
    lesions
        ``<participant>_<timestamp>_lesions.csv``, or None if the JSON can't be used:
        it is version 1.0.9 (re-export it from the Vectra software), it has no
        ``root.children``, or the lesions lack the ``nevi_confidence`` and
        ``majorAxisMM`` columns
    """
    import pandas as pd

    json_path = Path(json_file)
    problem = None
    if json_path.stem.split("_")[-1] == UNSUPPORTED_JSON_VERSION:
        problem = (
            f"Could not use JSON due to old JSON version ({UNSUPPORTED_JSON_VERSION}). "
            f"Please update it using the Vectra software: GUID: {participant}, "
            f"timestamp: {timestamp}"
        )
    else:
        ld = pd.read_json(json_path)
        if "root" not in ld or "children" not in ld["root"]:
            problem = (
                f"JSON at {json_path} for participant {participant} at timestamp "
                f"{timestamp} is missing 'root' or 'children' keys"
            )
        else:
            lesions = pd.DataFrame(ld["root"]["children"])
            if not all(c in lesions.columns for c in REQUIRED_LESION_COLUMNS):
                problem = (
                    f"JSON at {json_path} for participant {participant} at timestamp "
                    f"{timestamp} is missing required columns in 'children'"
                )
    if problem is not None:
        if error_if_unusable:
            raise ValueError(problem)
        logger.warning(problem)
        return None
    lesions = lesions.loc[:, ~lesions.columns.str.startswith("img")].copy()
    if "boundary" in lesions.columns:
        lesions = lesions.drop(columns=["boundary"])
    lesions["src_file"] = str(json_path)
    lesions["participant_guid"] = participant
    lesions["timestamp"] = timestamp
    out_path = Path.cwd() / f"{participant}_{timestamp}_lesions.csv"
    lesions.to_csv(out_path, index=False)
    return Csv(out_path)


@python.define(outputs={"combined": Csv, "per_participant": Directory})  # type: ignore[misc]
def CombineLesions(lesions: list[Csv | None]) -> tuple[Csv, Directory]:
    """Concatenate the per-participant lesion tables.

    Returns
    -------
    combined
        ``filtered_lesions.csv``, the lesions of all participants
    per_participant
        Directory holding each participant's ``<participant>_<timestamp>_lesions.csv``
    """
    import pandas as pd

    valid = [Path(c) for c in lesions if c is not None]
    if not valid:
        raise ValueError(
            "No valid JSON files found or all JSON files were invalid, so there are no "
            "lesions to combine"
        )
    per_participant = Path.cwd() / "participant_lesions"
    per_participant.mkdir()
    for csv in valid:
        shutil.copyfile(csv, per_participant / csv.name)
    combined = Path.cwd() / "filtered_lesions.csv"
    pd.concat([pd.read_csv(c) for c in valid], ignore_index=True).to_csv(
        combined, index=False
    )
    logger.info("Combined lesions of %d participants into %s", len(valid), combined)
    return Csv(combined), Directory(per_participant)


@workflow.define(outputs=["combined", "per_participant", "manifest"])  # type: ignore[misc]
def LesionExtraction(
    export_dir: Directory,
    min_size_mb: float = 1.0,
    max_participants: int | None = None,
) -> tuple[Csv, Directory, Csv]:
    """Tabulate the lesions detected at the baseline visit of every participant.

    Parameters
    ----------
    export_dir
        Root of the cleansed export
    min_size_mb
        JSONs smaller than this (in MB) are taken not to hold lesion data
    max_participants
        Only process the first N participants

    Returns
    -------
    combined
        The lesions of all participants
    per_participant
        Directory of per-participant lesion tables
    manifest
        The baseline JSON selected for each participant
    """
    find = workflow.add(
        FindBaselineLesionJsons(
            export_dir=export_dir,
            min_size_mb=min_size_mb,
            max_participants=max_participants,
        ),
        name="find",
    )
    extract = workflow.add(
        ExtractLesions()
        .split(
            ("json_file", "participant", "timestamp"),
            json_file=find.json_files,
            participant=find.participants,
            timestamp=find.timestamps,
        )
        .combine("json_file"),
        name="extract",
    )
    combine = workflow.add(CombineLesions(lesions=extract.lesions), name="combine")
    return combine.combined, combine.per_participant, find.manifest


@workflow.define(outputs=["lesions"])  # type: ignore[misc]
def SessionLesionExtraction(
    participant_dir: Directory, min_size_mb: float = 1.0
) -> Csv:
    """Tabulate the lesions detected at one participant's baseline visit.

    The session-level counterpart of LesionExtraction, which fails if the baseline JSON
    can't be used rather than skipping it.

    Parameters
    ----------
    participant_dir
        The participant's folder of the export (e.g. a session's Vectra export)
    min_size_mb
        JSONs smaller than this (in MB) are taken not to hold lesion data

    Returns
    -------
    lesions
        ``<participant>_<timestamp>_lesions.csv``, one row per lesion
    """
    find = workflow.add(
        FindSessionLesionJson(participant_dir=participant_dir, min_size_mb=min_size_mb),
        name="find",
    )
    extract = workflow.add(
        ExtractLesions(
            json_file=find.json_file,
            participant=find.participant,
            timestamp=find.timestamp,
            error_if_unusable=True,
        ),
        name="extract",
    )
    return extract.lesions


__all__: ty.List[str] = [
    "FindSessionLesionJson",
    "SessionLesionExtraction",
    "FindBaselineLesionJsons",
    "ExtractLesions",
    "CombineLesions",
    "LesionExtraction",
]
