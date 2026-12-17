from pathlib import Path

import pandas as pd
import pytest
from PIL import Image

from australianimagingservice.human.skin.tbp.acemid_interim_analysis import (
    AggregatePatientSeverity,
    MakeDualStreamTiles,
)
from australianimagingservice.human.skin.tbp.acemid_interim_analysis.inference import (
    TILE_COLUMNS,
    parse_tile_name,
)


@pytest.mark.parametrize(
    "name,expected",
    [
        ("7775-542_a10B_b3.jpg", ("7775-542", "a10", "b3")),
        (
            "06368481-ab_20221207140356_x_a1B_e9.jpg",
            ("06368481-ab_20221207140356_x", "a1", "e9"),
        ),
        ("guid_unparseable.jpg", ("guid", None, None)),
    ],
)
def test_parse_tile_name(
    name: str, expected: tuple[str, str | None, str | None]
) -> None:
    assert parse_tile_name(name) == expected


def test_make_dual_stream_tiles(tmp_path: Path) -> None:
    tiles_dir = tmp_path / "guid1"
    (tiles_dir / "QC_FAIL").mkdir(parents=True)
    Image.new("RGB", (693, 578), (200, 100, 50)).save(tiles_dir / "g_t_a1B_a1.jpg")
    Image.new("RGB", (693, 578)).save(tiles_dir / "QC_FAIL" / "g_t_a1B_a2.jpg")
    outputs = MakeDualStreamTiles(tiles_dir=tiles_dir)(cache_root=tmp_path / "cache")
    out_dir = Path(outputs.dual_stream_dir)
    assert [p.name for p in out_dir.iterdir()] == ["g_t_a1B_a1.jpg"]
    with Image.open(out_dir / "g_t_a1B_a1.jpg") as im:
        assert im.size == (693, 1156)
        r, g, b = im.getpixel((300, 100))
        assert r > g > b  # colour on top
        r, g, b = im.getpixel((300, 900))
        assert max(r, g, b) - min(r, g, b) <= 2  # greyscale below


def _tile_row(tile: str, pid: str, probs: tuple[float, float, float]) -> dict:
    classes = ["mild", "moderate", "severe"]
    return {
        "tile": tile,
        "patient_id": pid,
        "camera": "a1",
        "grid_cell": "a1",
        "p_mild": probs[0],
        "p_moderate": probs[1],
        "p_severe": probs[2],
        "pred_photodamage": classes[max(range(3), key=lambda i: probs[i])],
        "pg_low": 1.0,
        "pg_medium": 0.0,
        "pg_high": 0.0,
        "pred_pigmentation": "low",
    }


def test_aggregate_patient_severity(tmp_path: Path) -> None:
    per_tile = tmp_path / "per_tile_predictions.csv"
    pd.DataFrame(
        [
            _tile_row("t1", "0001", (0.8, 0.2, 0.0)),
            _tile_row("t2", "0001", (0.6, 0.4, 0.0)),
            _tile_row("t3", "0002", (0.0, 0.2, 0.8)),
        ],
        columns=TILE_COLUMNS,
    ).to_csv(per_tile, index=False)
    outputs = AggregatePatientSeverity(per_tile=per_tile)(cache_root=tmp_path / "cache")
    df = pd.read_csv(outputs.per_patient, dtype={"patient_id": str})
    assert list(df["patient_id"]) == ["0002", "0001"]  # most severe first, IDs kept
    assert list(df["n_tiles"]) == [1, 2]
    assert df["severity_score"].tolist() == pytest.approx([1.8, 0.3])
    assert list(df["modal_class"]) == ["severe", "mild"]
    assert df["frac_mild"].tolist() == pytest.approx([0.0, 1.0])
    assert df["pigmentation_score"].tolist() == pytest.approx([0.0, 0.0])
