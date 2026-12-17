"""Convert a participant's baseline Vectra WB360 photos into skin tiles.

Ported from ``Script 2 - Image tiling/script_2.py`` of the ACEMID-Interim-Analysis
repository (Adam Mothershaw, The University of Queensland). For each participant it:

1. finds the baseline capture folder,
2. converts each "B" view Canon raw photo (CR2/CR3) to PNG and rotates it to portrait,
3. cuts each PNG into a 5 x 9 grid of JPEG tiles, and
4. rejects tiles that are on a fixed reject list or show too little skin.

Pydra replaces the original's thread pools: the conversion, tiling and QC of each
photo is a separate node of the workflow, and the cache means an interrupted run
resumes without reconverting the photos.

The cleansed export is laid out as::

    <export_dir>/<participant>/<timestamp>/<prefix>_<camera>B.CR2
"""

import logging
import shutil
import string
import subprocess
import typing as ty
from pathlib import Path

from fileformats.generic import Directory, File
from fileformats.image import Jpeg, Png
from fileformats.text import Csv
from pydra.compose import python, workflow

logger = logging.getLogger(__name__)

CANON_RAW_EXTS = (".crw", ".cr2", ".cr3")

# Lower bound on the number of Canon raw files in a baseline folder. There should be 46
# or 92, depending on the version of the WB360, but this allows for broken cameras,
# missing files, etc.
MIN_BASELINE_RAW_FILES = 44

# Camera models whose raws are converted by the v1 converter, all others use v2
V1_CONVERTER_CAMERA_MODELS = ("Canon EOS Rebel T6", "Canon EOS 6D")

# Cameras whose photos are rotated 90 deg CCW to portrait, the others are rotated 270.
# Keep in step with ROT90 in avatar.py, which maps vertices onto the tiles.
ROTATE_90_CCW_CAMERAS = (
    "a1B",
    "a2B",
    "a5B",
    "a10B",
    "a13B",
    "a14B",
    "f1B",
    "f2B",
    "f5B",
    "f10B",
    "f13B",
    "f14B",
)

N_TILE_COLUMNS = 5
N_TILE_ROWS = 9

MIN_SKIN_PROPORTION = 0.33

# "<camera>_<tile>" of tiles that are always rejected (as in the original script, which
# includes "a14B_1a", presumably meant to be "a14B_a1")
DEFAULT_REJECTED_TILES = (
    "a1B_b9",
    "a1B_d1",
    "a1B_d2",
    "a1B_d3",
    "a1B_d4",
    "a1B_d5",
    "a1B_e1",
    "a1B_e2",
    "a1B_e3",
    "a1B_e4",
    "a1B_e5",
    "a1B_e6",
    "a1B_e7",
    "a1B_e8",
    "a1B_e9",
    "a14B_1a",
    "a14B_a2",
    "a14B_a3",
    "a14B_a4",
    "a14B_a5",
    "a14B_a6",
    "a14B_a7",
    "a14B_b2",
    "a14B_d9",
)


def skin_proportion(image: ty.Any) -> float:
    """The proportion of pixels in a PIL image whose colour falls in the skin range.

    A pixel counts as skin if it matches in both HSV (H <= 24, the Pillow equivalent of
    OpenCV's H <= 17, and 15 <= S <= 170) and YCbCr (135 <= Cr <= 180 and
    85 <= Cb <= 135). A vectorised version of the per-pixel loop in the original
    script, which gives identical results.
    """
    import numpy as np

    rgb = image.convert("RGB")
    hsv = np.asarray(rgb.convert("HSV"), dtype=np.int32)
    ycbcr = np.asarray(rgb.convert("YCbCr"), dtype=np.int32)
    h, s = hsv[..., 0], hsv[..., 1]
    cb, cr = ycbcr[..., 1], ycbcr[..., 2]
    hsv_match = (h <= 24) & (s >= 15) & (s <= 170)
    ycbcr_match = (cr >= 135) & (cr <= 180) & (cb >= 85) & (cb <= 135)
    n_skin = int((hsv_match & ycbcr_match).sum())
    n_pixels = int(rgb.width) * int(rgb.height)
    return n_skin / n_pixels


@python.define(outputs={"capture_dir": Directory})  # type: ignore[misc]
def FindBaselineCapture(
    participant_dir: Directory, min_raw_files: int = MIN_BASELINE_RAW_FILES
) -> Directory:
    """Find the folder of a participant's baseline capture.

    The baseline is taken to be the alphabetically first subfolder holding at least
    ``min_raw_files`` Canon raw files.

    Returns
    -------
    capture_dir
        The baseline capture folder
    """
    participant_path = Path(participant_dir)
    for subfolder in sorted(p for p in participant_path.iterdir() if p.is_dir()):
        n_raw = sum(
            1 for p in subfolder.iterdir() if p.suffix.lower() in CANON_RAW_EXTS
        )
        if n_raw >= min_raw_files:
            logger.info("Found baseline folder: %s", subfolder)
            return Directory(subfolder)
    raise FileNotFoundError(
        f"No subfolder of {participant_path} holds at least {min_raw_files} Canon raw "
        "files"
    )


@python.define(
    outputs={
        "raw_images": list[File],
        "raw_type": str,
        "camera_model": str,
        "participant": str,
        "timestamp": str,
    }
)  # type: ignore[misc]
def ListRawImages(capture_dir: Directory) -> tuple[list[File], str, str, str, str]:
    """List the "B" view raw photos of a capture and detect how to convert them.

    Returns
    -------
    raw_images
        The ``*B.CR2`` and ``*B.CR3`` files of the capture
    raw_type
        "CR3" if most of the photos are CR3, otherwise "CR2"
    camera_model
        The camera model read from the EXIF of the first photo, or "" if it has none
    participant
        The participant GUID (the name of the capture folder's parent)
    timestamp
        The capture timestamp (the name of the capture folder)
    """
    from PIL import Image

    capture_path = Path(capture_dir)
    cr2s = sorted(capture_path.glob("*B.CR2"))
    cr3s = sorted(capture_path.glob("*B.CR3"))
    raw_files = cr2s + cr3s
    if not raw_files:
        raise FileNotFoundError(f"No *B.CR2 or *B.CR3 files found in {capture_path}")
    raw_type = "CR3" if len(cr3s) > len(cr2s) else "CR2"
    with Image.open(raw_files[0]) as im:
        camera_model = im.getexif().get(0x0110) or ""  # EXIF model tag
    logger.info("Detected raw type %s and camera model '%s'", raw_type, camera_model)
    return (
        [File(p) for p in raw_files],
        raw_type,
        str(camera_model).strip(),
        capture_path.parent.name,
        capture_path.name,
    )


@python.define(outputs={"image": Png})  # type: ignore[misc]
def ConvertRawImage(
    raw_image: File,
    participant: str,
    timestamp: str,
    raw_type: str,
    camera_model: str,
    converter_v1: File,
    converter_v2: File,
    use_wine: bool = False,
) -> Png:
    """Convert a Canon raw photo to PNG and rotate it to portrait.

    The v1 converter (``convertCR2.exe``) is used for the Canon EOS Rebel T6 and 6D,
    and the v2 converter (``WbRawToPng.exe``) for all other cameras. Both are Windows
    executables supplied with the WB360, so off Windows set ``use_wine``.

    Landscape images are rotated 90 deg CCW for the cameras in
    ``ROTATE_90_CCW_CAMERAS`` and 270 deg for the others.

    Parameters
    ----------
    raw_image
        The ``<prefix>_<camera>B.CR2`` (or CR3) file
    participant, timestamp
        Used to name the PNG
    raw_type
        "CR2" or "CR3" (CR3 files are converted with ``-m xp``)
    camera_model
        The EXIF camera model, which selects the converter
    converter_v1, converter_v2
        Paths to ``convertCR2.exe`` and ``WbRawToPng.exe``
    use_wine
        Run the converter with wine

    Returns
    -------
    image
        ``<participant>_<timestamp>_<raw stem>.png``
    """
    from PIL import Image

    raw_path = Path(raw_image)
    out_path = Path.cwd() / f"{participant}_{timestamp}_{raw_path.stem}.png"
    converter = (
        converter_v1 if camera_model in V1_CONVERTER_CAMERA_MODELS else converter_v2
    )
    args = (
        (["wine"] if use_wine else [])
        + [str(converter), "-i", str(raw_path), "-o", str(out_path)]
        + (["-m", "xp"] if raw_type == "CR3" else [])
    )
    subprocess.run(args, check=True)

    camera_id = out_path.stem.split("_")[-1]
    with Image.open(out_path) as im:
        if im.height > im.width:
            return Png(out_path)
        rotation = (
            Image.Transpose.ROTATE_90
            if camera_id in ROTATE_90_CCW_CAMERAS
            else Image.Transpose.ROTATE_270
        )
        rotated = im.transpose(rotation)
    rotated.save(out_path, format="PNG")
    return Png(out_path)


@python.define(outputs={"tiles": list[Jpeg]})  # type: ignore[misc]
def TileImage(
    image: Png, n_columns: int = N_TILE_COLUMNS, n_rows: int = N_TILE_ROWS
) -> list[Jpeg]:
    """Cut an image into a grid of JPEG tiles.

    Columns are lettered (a, b, ...) from the left and rows numbered (1, 2, ...) from
    the top, so the tiles of ``<stem>.png`` are named ``<stem>_a1.jpg``,
    ``<stem>_a2.jpg``, ... They are saved at quality 95 without chroma subsampling.

    Returns
    -------
    tiles
        The tiles, column by column
    """
    from PIL import Image

    source = Path(image).stem
    tiles = []
    with Image.open(image) as im:
        tile_width = im.width / n_columns
        tile_height = im.height / n_rows
        for i in range(n_columns):
            for j in range(n_rows):
                box = (
                    round(i * tile_width),
                    round(j * tile_height),
                    round((i + 1) * tile_width),
                    round((j + 1) * tile_height),
                )
                out_path = (
                    Path.cwd() / f"{source}_{string.ascii_lowercase[i]}{j + 1}.jpg"
                )
                im.crop(box).save(out_path, format="JPEG", quality=95, subsampling=0)
                tiles.append(Jpeg(out_path))
    return tiles


@python.define(outputs={"passed": list[Jpeg], "rejected": list[Jpeg], "report": Csv})  # type: ignore[misc]
def QcTiles(
    tiles: list[Jpeg],
    min_skin_proportion: float = MIN_SKIN_PROPORTION,
    rejected_tiles: list[str] = list(DEFAULT_REJECTED_TILES),
) -> tuple[list[Jpeg], list[Jpeg], Csv]:
    """Reject tiles that are on the reject list or show too little skin.

    Parameters
    ----------
    tiles
        Tiles named ``<participant>_<timestamp>_<camera>_<tile>.jpg``
    min_skin_proportion
        Tiles with a lower proportion of skin pixels (see ``skin_proportion``) are
        rejected
    rejected_tiles
        ``<camera>_<tile>`` of tiles that are always rejected

    Returns
    -------
    passed
        The tiles that passed
    rejected
        The tiles that failed
    report
        CSV with the result of each tile: tile, result ("pass" or "reject"),
        skin_proportion and reason
    """
    import pandas as pd
    from PIL import Image

    passed: list[Jpeg] = []
    rejected: list[Jpeg] = []
    rows: list[dict[str, ty.Any]] = []
    for tile in tiles:
        tile_path = Path(tile)
        tile_id = "_".join(tile_path.stem.split("_")[-2:])
        proportion = None
        reason: str | None
        if tile_id in rejected_tiles:
            reason = "tile is in reject list"
        else:
            with Image.open(tile_path) as im:
                proportion = skin_proportion(im)
            reason = (
                None
                if proportion >= min_skin_proportion
                else f"skin proportion too low: {proportion:.2f}"
            )
        if reason is None:
            passed.append(tile)
        else:
            rejected.append(tile)
        rows.append(
            {
                "tile": tile_path.name,
                "result": "pass" if reason is None else "reject",
                "skin_proportion": proportion,
                "reason": reason,
            }
        )
    report = Path.cwd() / "tile_qc.csv"
    pd.DataFrame(rows, columns=["tile", "result", "skin_proportion", "reason"]).to_csv(
        report, index=False
    )
    return passed, rejected, Csv(report)


@python.define(outputs={"tiles_dir": Directory, "qc_report": Csv})  # type: ignore[misc]
def CollateTiles(
    passed: list[list[Jpeg]],
    rejected: list[list[Jpeg]],
    reports: list[Csv],
    participant: str,
) -> tuple[Directory, Csv]:
    """Gather the tiles of all photos into one directory.

    Returns
    -------
    tiles_dir
        Directory named after the participant, holding the tiles that passed QC, with
        those that failed in its ``QC_FAIL`` subdirectory (the layout of the original
        script's ``2_tiles/<participant>`` folders)
    qc_report
        The QC results of every tile
    """
    import pandas as pd

    tiles_dir = Path.cwd() / participant
    fail_dir = tiles_dir / "QC_FAIL"
    fail_dir.mkdir(parents=True)
    for tile in (t for ts in passed for t in ts):
        shutil.copyfile(tile, tiles_dir / Path(tile).name)
    for tile in (t for ts in rejected for t in ts):
        shutil.copyfile(tile, fail_dir / Path(tile).name)
    df = pd.concat([pd.read_csv(r) for r in reports], ignore_index=True)
    qc_report = Path.cwd() / f"{participant}_tile_qc.csv"
    df.to_csv(qc_report, index=False)
    n_total = len(df)
    n_pass = int((df["result"] == "pass").sum())
    logger.info(
        "QC results for %s: %d tiles checked, %d passed (%.2f%%), %d rejected (%.2f%%)",
        participant,
        n_total,
        n_pass,
        100 * n_pass / n_total if n_total else 0,
        n_total - n_pass,
        100 * (n_total - n_pass) / n_total if n_total else 0,
    )
    return Directory(tiles_dir), Csv(qc_report)


@workflow.define(
    outputs=["tiles_dir", "qc_report", "converted_images", "capture_dir", "participant"]
)  # type: ignore[misc]
def TilePreparation(
    participant_dir: Directory,
    converter_v1: File,
    converter_v2: File,
    use_wine: bool = False,
    min_raw_files: int = MIN_BASELINE_RAW_FILES,
    min_skin_proportion: float = MIN_SKIN_PROPORTION,
    rejected_tiles: list[str] = list(DEFAULT_REJECTED_TILES),
) -> tuple[Directory, Csv, list[Png], Directory, str]:
    """Convert a participant's baseline photos into QC'd skin tiles.

    The photos are converted, tiled and QC'd in parallel (one node per photo).

    Parameters
    ----------
    participant_dir
        The participant's folder of the cleansed export
    converter_v1, converter_v2
        Paths to ``convertCR2.exe`` and ``WbRawToPng.exe``
    use_wine
        Run the converters with wine (needed off Windows)
    min_raw_files
        The minimum number of Canon raw files in the baseline capture folder
    min_skin_proportion
        Tiles with a lower proportion of skin pixels are rejected
    rejected_tiles
        ``<camera>_<tile>`` of tiles that are always rejected

    Returns
    -------
    tiles_dir
        The tiles that passed QC, with those that failed in ``QC_FAIL/``
    qc_report
        The QC result of each tile
    converted_images
        The portrait PNG of each photo
    capture_dir
        The baseline capture folder
    participant
        The participant GUID
    """
    find = workflow.add(
        FindBaselineCapture(
            participant_dir=participant_dir, min_raw_files=min_raw_files
        ),
        name="find",
    )
    raws = workflow.add(ListRawImages(capture_dir=find.capture_dir), name="list_raws")
    convert = workflow.add(
        ConvertRawImage(
            participant=raws.participant,
            timestamp=raws.timestamp,
            raw_type=raws.raw_type,
            camera_model=raws.camera_model,
            converter_v1=converter_v1,
            converter_v2=converter_v2,
            use_wine=use_wine,
        ).split(raw_image=raws.raw_images),
        name="convert",
    )
    tile = workflow.add(TileImage(image=convert.image), name="tile")
    qc = workflow.add(
        QcTiles(
            tiles=tile.tiles,
            min_skin_proportion=min_skin_proportion,
            rejected_tiles=rejected_tiles,
        ).combine("convert.raw_image"),
        name="qc",
    )
    collate = workflow.add(
        CollateTiles(
            passed=qc.passed,
            rejected=qc.rejected,
            reports=qc.report,
            participant=raws.participant,
        ),
        name="collate",
    )
    return (
        collate.tiles_dir,
        collate.qc_report,
        convert.image,
        find.capture_dir,
        raws.participant,
    )


__all__ = [
    "skin_proportion",
    "FindBaselineCapture",
    "ListRawImages",
    "ConvertRawImage",
    "TileImage",
    "QcTiles",
    "CollateTiles",
    "TilePreparation",
]
