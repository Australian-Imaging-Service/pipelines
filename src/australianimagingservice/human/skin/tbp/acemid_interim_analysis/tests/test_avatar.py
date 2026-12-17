import numpy as np
import pandas as pd
import pytest
from PIL import Image

from australianimagingservice.human.skin.tbp.acemid_interim_analysis.avatar import (
    ROT90,
    build_severity_grids,
    cell_of,
    get_rotation,
    normalise_prediction_columns,
    orig_to_rotated,
    severity_to_rgb,
)
from australianimagingservice.human.skin.tbp.acemid_interim_analysis.tiling import (
    ROTATE_90_CCW_CAMERAS,
)


def test_rotation_tables_match() -> None:
    assert ROT90 == set(ROTATE_90_CCW_CAMERAS)
    assert get_rotation("a1B") == 90
    assert get_rotation("a3B") == 270


@pytest.mark.parametrize("camera", ["a1B", "a3B"])
def test_orig_to_rotated_matches_tiling(camera: str) -> None:
    """A pixel of the original photo maps to where ConvertRawImage rotates it"""
    W, H = 13, 7
    u, v = 3, 5
    im = Image.new("L", (W, H))
    im.putpixel((u, v), 255)
    transpose = (
        Image.Transpose.ROTATE_90
        if camera in ROTATE_90_CCW_CAMERAS
        else Image.Transpose.ROTATE_270
    )
    rotated = np.asarray(im.transpose(transpose))
    ur, vr = orig_to_rotated(u, v, W, H, get_rotation(camera))
    assert rotated.shape == (W, H)
    assert rotated[vr, ur] == 255


def test_cell_of() -> None:
    # Rotated image is 3465 wide (5 columns) and 5202 high (9 rows)
    assert cell_of(0, 0, 3465, 5202) == "a1"
    assert cell_of(3464, 5201, 3465, 5202) == "e9"
    assert cell_of(693 * 2 + 1, 578 * 3 + 1, 3465, 5202) == "c4"


def test_build_severity_grids() -> None:
    df = pd.DataFrame(
        {
            "camera": ["a1", "a1", "a1", "f2"],
            "grid_cell": ["b3", "b3", "c4", "a1"],
            "p_mild": [1.0, 0.0, 0.0, 0.5],
            "p_moderate": [0.0, 1.0, 0.0, 0.5],
            "p_severe": [0.0, 0.0, 1.0, 0.0],
        }
    )
    assert build_severity_grids(df) == {
        "a1": {"b3": 0.5, "c4": 2.0},
        "f2": {"a1": 0.5},
    }


def test_normalise_prediction_columns() -> None:
    df = pd.DataFrame(
        {"pred_photodamage": ["Mild", "severe"], "p_mild": [1, 0], "p_moderate": [0, 0]}
    )
    assert list(normalise_prediction_columns(df)["pred"]) == [0, 2]
    df = pd.DataFrame(
        {"p_mild": [0.1, 0.7], "p_moderate": [0.8, 0.2], "p_severe": [0.1, 0.1]}
    )
    assert list(normalise_prediction_columns(df)["pred"]) == [1, 0]


def test_severity_to_rgb() -> None:
    rgb = severity_to_rgb(np.array([0.0, 2.0]))
    assert rgb[0] == pytest.approx([0x2C / 255, 0x8A / 255, 0x4A / 255])
    assert rgb[1] == pytest.approx([0xC0 / 255, 0x39 / 255, 0x2B / 255])
