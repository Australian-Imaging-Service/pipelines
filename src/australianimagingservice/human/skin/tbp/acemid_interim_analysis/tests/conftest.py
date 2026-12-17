import stat
from pathlib import Path

import pytest
from acemid_test_utils import FAKE_CONVERTER


@pytest.fixture
def fake_converter(tmp_path: Path) -> Path:
    path = tmp_path / "fake_converter"
    path.write_text(FAKE_CONVERTER)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path
