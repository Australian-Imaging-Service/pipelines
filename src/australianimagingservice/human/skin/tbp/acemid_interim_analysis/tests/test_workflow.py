"""End-to-end runs of the top-level workflows on a synthetic export.

The photodamage model needs torch, open_clip and weights that aren't distributed, so it
is replaced by a stand-in that scores tiles by their mean redness.
"""

from pathlib import Path

import pandas as pd
import pytest
from acemid_test_utils import LESIONS, make_capture, write_lesion_json
from fileformats.application import Json
from fileformats.generic import Directory, File
from fileformats.text import Csv
from PIL import Image
from pydra.compose import python

from australianimagingservice.human.skin.tbp.acemid_interim_analysis import (
    InterimAnalysis,
    PhotodamageAnalysis,
    workflow as acemid_workflow,
)
from australianimagingservice.human.skin.tbp.acemid_interim_analysis.inference import (
    TILE_COLUMNS,
    parse_tile_name,
)

CAMERAS = ["a1B", "a3B", "f2B"]


@python.define(outputs={"per_tile": Csv})  # type: ignore[misc]
def FakePredictPhotodamage(
    tiles_dir: Directory,
    checkpoint: File,
    model_config: Json | None = None,
    batch_size: int = 128,
    num_workers: int = 4,
    gpu: int = 0,
    limit: int = 0,
) -> Csv:
    rows = []
    for tile in sorted(Path(tiles_dir).glob("*.jpg")):
        with Image.open(tile) as im:
            assert im.height == 2 * round(90 / 9)  # dual-stream tiles
            red = sum(im.convert("RGB").getpixel((0, 0))[:1]) / 255
        pid, cam, cell = parse_tile_name(tile.name)
        rows.append(
            {
                "tile": tile.name,
                "patient_id": pid,
                "camera": cam,
                "grid_cell": cell,
                "p_mild": 1 - red,
                "p_moderate": red,
                "p_severe": 0.0,
                "pred_photodamage": "moderate" if red > 0.5 else "mild",
                "pg_low": 1.0,
                "pg_medium": 0.0,
                "pg_high": 0.0,
                "pred_pigmentation": "low",
            }
        )
    out_path = Path.cwd() / "per_tile_predictions.csv"
    pd.DataFrame(rows, columns=TILE_COLUMNS).to_csv(out_path, index=False)
    return Csv(out_path)


@pytest.fixture
def fake_predictor(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(acemid_workflow, "PredictPhotodamage", FakePredictPhotodamage)


def test_photodamage_analysis(
    tmp_path: Path, fake_converter: Path, fake_predictor: None
) -> None:
    participant = tmp_path / "export" / "guid1"
    make_capture(participant / "20220101000000", CAMERAS)
    checkpoint = tmp_path / "best.pt"
    checkpoint.write_bytes(b"weights")

    outputs = PhotodamageAnalysis(
        participant_dir=participant,
        checkpoint=checkpoint,
        converter_v1=fake_converter,
        converter_v2=fake_converter,
        min_raw_files=3,
    )(cache_root=tmp_path / "cache", worker="debug")

    per_tile = pd.read_csv(outputs.per_tile)
    n_passed = len(list(Path(outputs.tiles_dir).glob("*.jpg")))
    assert len(per_tile) == n_passed > 0
    assert set(per_tile["patient_id"]) == {"guid1_20220101000000_x"}
    assert set(per_tile["camera"]) <= {c[:-1] for c in CAMERAS}
    per_patient = pd.read_csv(outputs.per_patient)
    assert len(per_patient) == 1
    assert outputs.sundamage_panel is None  # make_avatar not set


def test_interim_analysis(
    tmp_path: Path, fake_converter: Path, fake_predictor: None
) -> None:
    export = tmp_path / "export"
    for guid in ("guid1", "guid2"):
        make_capture(export / guid / "20220101000000", CAMERAS)
        write_lesion_json(export, guid, "20220101000000", "1.0.10", LESIONS)
    (export / "guid3" / "20220101000000").mkdir(parents=True)  # no imaging data
    write_lesion_json(export, "guid3", "20220101000000", "1.0.10", LESIONS)
    checkpoint = tmp_path / "best.pt"
    checkpoint.write_bytes(b"weights")

    outputs = InterimAnalysis(
        export_dir=export,
        checkpoint=checkpoint,
        converter_v1=fake_converter,
        converter_v2=fake_converter,
        min_json_size_mb=0,
        min_raw_files=3,
    )(cache_root=tmp_path / "cache", worker="debug")

    lesions = pd.read_csv(outputs.lesions)
    assert sorted(lesions["participant_guid"].unique()) == ["guid1", "guid2", "guid3"]
    per_tile = pd.read_csv(outputs.per_tile)
    assert set(per_tile["patient_id"]) == {
        "guid1_20220101000000_x",
        "guid2_20220101000000_x",
    }
    assert len(pd.read_csv(outputs.per_patient)) == 2
