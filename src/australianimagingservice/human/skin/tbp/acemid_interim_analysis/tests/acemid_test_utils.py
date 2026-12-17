"""Synthetic stand-ins for a cleansed ACEMID export"""

import hashlib
import json
import sys
import typing as ty
from pathlib import Path

from PIL import Image

SKIN_RGB = (224, 172, 140)
NOT_SKIN_RGB = (60, 60, 200)

# Writes a landscape PNG, skin on the left half, as the WB360 converters would (they
# are called as `<converter> -i <raw> -o <png> [-m xp]`). The image is varied a little
# by the raw's content, because pydra hashes files by content, so identical outputs
# would be taken from the cache under the name of the first.
FAKE_CONVERTER = f"""#!{sys.executable}
import hashlib, sys
from PIL import Image
args = sys.argv[1:]
raw, out = args[args.index("-i") + 1], args[args.index("-o") + 1]
shade = hashlib.md5(open(raw, "rb").read()).digest()[0] % 8
im = Image.new("RGB", (90, 54), {NOT_SKIN_RGB!r})
im.paste(Image.new("RGB", (45, 54), {SKIN_RGB!r}), (0, 0))
im.putpixel((89, 53), (shade, shade, shade))
im.save(out)
"""


def make_capture(capture_dir: Path, cameras: ty.Sequence[str]) -> None:
    """Write a dummy "raw" file (a TIFF, which Pillow can open) for each camera.

    Each file differs, as pydra hashes files and directories by their content, so
    identical inputs would share cached results.
    """
    capture_dir.mkdir(parents=True)
    for cam in cameras:
        shade = hashlib.md5(f"{capture_dir.parent.name}/{cam}".encode()).digest()[0]
        Image.new("RGB", (8, 8), (shade, shade, shade)).save(
            capture_dir / f"x_{cam}.CR2", format="TIFF"
        )


def write_lesion_json(
    export_dir: Path,
    participant: str,
    timestamp: str,
    version: str,
    children: list[dict[str, ty.Any]],
) -> Path:
    analysis = export_dir / participant / timestamp / "analysis"
    analysis.mkdir(parents=True, exist_ok=True)
    path = analysis / f"lesion_data_{version}.json"
    path.write_text(json.dumps({"root": {"children": children}}))
    return path


LESIONS = [
    {
        "uuid": "a",
        "nevi_confidence": 90,
        "majorAxisMM": 3.0,
        "img0": "x",
        "boundary": [1, 2],
    },
    {
        "uuid": "b",
        "nevi_confidence": 50,
        "majorAxisMM": 1.0,
        "img0": "y",
        "boundary": [3, 4],
    },
]
