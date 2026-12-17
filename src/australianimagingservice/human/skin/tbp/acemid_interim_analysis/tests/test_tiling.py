from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from acemid_test_utils import NOT_SKIN_RGB, SKIN_RGB, make_capture
from PIL import Image

from australianimagingservice.human.skin.tbp.acemid_interim_analysis import (
    ConvertRawImage,
    FindBaselineCapture,
    QcTiles,
    TileImage,
    TilePreparation,
)
from australianimagingservice.human.skin.tbp.acemid_interim_analysis.tiling import (
    skin_proportion,
)


def _skin_proportion_loop(im: Image.Image) -> float:
    """The per-pixel implementation from the original script_2.py"""
    im = im.convert("RGB")
    skin_pixels = 0
    for (h, s, v), (y, cb, cr) in zip(
        im.convert("HSV").getdata(), im.convert("YCbCr").getdata()
    ):
        if h <= 24 and 15 <= s <= 170 and 135 <= cr <= 180 and 85 <= cb <= 135:
            skin_pixels += 1
    return skin_pixels / (im.width * im.height)


def test_skin_proportion_matches_original() -> None:
    rng = np.random.default_rng(0)
    # Random colours concentrated around skin tones, so both branches are exercised
    base = np.array(SKIN_RGB, dtype=float)
    pixels = np.clip(base + rng.normal(0, 40, size=(64, 48, 3)), 0, 255)
    im = Image.fromarray(pixels.astype(np.uint8))
    assert 0.05 < skin_proportion(im) < 0.95
    assert skin_proportion(im) == _skin_proportion_loop(im)


def test_find_baseline_capture(tmp_path: Path) -> None:
    participant = tmp_path / "guid1"
    make_capture(participant / "20200101000000", ["a1B"])  # too few raws
    make_capture(participant / "20210101000000", ["a1B", "a2B", "a3B"])
    make_capture(participant / "20220101000000", ["a1B", "a2B", "a3B"])
    outputs = FindBaselineCapture(participant_dir=participant, min_raw_files=3)(
        cache_root=tmp_path / "cache"
    )
    assert Path(outputs.capture_dir).name == "20210101000000"


@pytest.mark.parametrize(
    "camera,skin_at_top", [("a1B", False), ("a3B", True), ("f14B", False)]
)
def test_convert_raw_image(
    tmp_path: Path, fake_converter: Path, camera: str, skin_at_top: bool
) -> None:
    capture = tmp_path / "guid1" / "20220101000000"
    make_capture(capture, [camera])
    # The 6D's raws must go to the v1 converter, so the v2 one fails if called
    failing_converter = tmp_path / "failing_converter"
    failing_converter.write_text("#!/bin/sh\nexit 1\n")
    failing_converter.chmod(0o755)
    outputs = ConvertRawImage(
        raw_image=capture / f"x_{camera}.CR2",
        participant="guid1",
        timestamp="20220101000000",
        raw_type="CR2",
        camera_model="Canon EOS 6D",
        converter_v1=fake_converter,
        converter_v2=failing_converter,
    )(cache_root=tmp_path / "cache")
    assert Path(outputs.image).name == f"guid1_20220101000000_x_{camera}.png"
    with Image.open(outputs.image) as im:
        assert im.size == (54, 90)  # rotated to portrait
        top = im.convert("RGB").getpixel((27, 10))
    assert (top == SKIN_RGB) == skin_at_top


def test_tile_image(tmp_path: Path) -> None:
    image = tmp_path / "guid1_20220101000000_x_a3B.png"
    Image.new("RGB", (50, 90)).save(image)
    outputs = TileImage(image=image)(cache_root=tmp_path / "cache")
    names = [Path(t).name for t in outputs.tiles]
    assert len(names) == 45
    assert names[:2] == [
        "guid1_20220101000000_x_a3B_a1.jpg",
        "guid1_20220101000000_x_a3B_a2.jpg",
    ]
    assert names[-1] == "guid1_20220101000000_x_a3B_e9.jpg"
    with Image.open(outputs.tiles[0]) as im:
        assert im.size == (10, 10)


def test_qc_tiles(tmp_path: Path) -> None:
    tiles = {}
    for name, colour in [
        ("g_t_x_a3B_a1", SKIN_RGB),
        ("g_t_x_a3B_a2", NOT_SKIN_RGB),
        ("g_t_x_a1B_e9", SKIN_RGB),  # on the reject list
    ]:
        tiles[name] = tmp_path / f"{name}.jpg"
        Image.new("RGB", (20, 20), colour).save(tiles[name], quality=95)
    outputs = QcTiles(tiles=list(tiles.values()))(cache_root=tmp_path / "cache")
    assert [Path(t).stem for t in outputs.passed] == ["g_t_x_a3B_a1"]
    assert [Path(t).stem for t in outputs.rejected] == ["g_t_x_a3B_a2", "g_t_x_a1B_e9"]
    report = pd.read_csv(outputs.report)
    assert list(report["reason"].fillna("")) == [
        "",
        "skin proportion too low: 0.00",
        "tile is in reject list",
    ]


def test_tile_preparation_workflow(tmp_path: Path, fake_converter: Path) -> None:
    participant = tmp_path / "export" / "guid1"
    cameras = ["a1B", "a3B", "f2B"]
    make_capture(participant / "20220101000000", cameras)

    outputs = TilePreparation(
        participant_dir=participant,
        converter_v1=fake_converter,
        converter_v2=fake_converter,
        min_raw_files=3,
    )(cache_root=tmp_path / "cache", worker="debug")

    assert outputs.participant == "guid1"
    assert Path(outputs.capture_dir).name == "20220101000000"
    assert sorted(Path(i).name for i in outputs.converted_images) == [
        f"guid1_20220101000000_x_{c}.png" for c in cameras
    ]
    report = pd.read_csv(outputs.qc_report)
    assert len(report) == 3 * 45
    tiles_dir = Path(outputs.tiles_dir)
    assert tiles_dir.name == "guid1"
    passed = sorted(p.name for p in tiles_dir.glob("*.jpg"))
    failed = sorted(p.name for p in (tiles_dir / "QC_FAIL").glob("*.jpg"))
    assert len(passed) + len(failed) == 3 * 45
    assert passed == sorted(report.loc[report["result"] == "pass", "tile"])
    # a3B is rotated 270 deg, so its skin ends up in the top rows
    assert "guid1_20220101000000_x_a3B_c1.jpg" in passed
    assert "guid1_20220101000000_x_a3B_c9.jpg" in failed
    # a1B is rotated 90 deg, so its skin ends up in the bottom rows
    assert "guid1_20220101000000_x_a1B_c9.jpg" in passed
    # ...but is on the reject list
    assert "guid1_20220101000000_x_a1B_e9.jpg" in failed
