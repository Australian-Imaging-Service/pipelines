from pathlib import Path

import pandas as pd
import pytest
from acemid_test_utils import LESIONS, write_lesion_json

from australianimagingservice.human.skin.tbp.acemid_interim_analysis import (
    ExtractLesions,
    FindBaselineLesionJsons,
    FindSessionLesionJson,
    LesionExtraction,
    SessionLesionExtraction,
)


def test_find_baseline_lesion_jsons(tmp_path: Path) -> None:
    export = tmp_path / "export"
    write_lesion_json(export, "p1", "20220101000000", "1.0.9", LESIONS)
    newest = write_lesion_json(export, "p1", "20220101000000", "1.0.10", LESIONS)
    write_lesion_json(export, "p1", "20230101000000", "1.0.12", LESIONS)  # follow-up
    p2 = write_lesion_json(export, "p2", "20220505000000", "1.0.11", LESIONS)
    # Not in an "analysis" folder at the expected depth
    (export / "p3" / "analysis").mkdir(parents=True)
    (export / "p3" / "analysis" / "lesion_data_1.0.11.json").write_text("{}")

    outputs = FindBaselineLesionJsons(export_dir=export, min_size_mb=0)(
        cache_root=tmp_path / "cache"
    )
    # Earliest visit, and 1.0.10 is newer than 1.0.9
    assert [Path(j) for j in outputs.json_files] == [newest, p2]
    assert outputs.participants == ["p1", "p2"]
    assert outputs.timestamps == ["20220101000000", "20220505000000"]
    manifest = pd.read_csv(outputs.manifest, dtype=str)
    assert list(manifest["json_version"]) == ["1.0.10", "1.0.11"]

    limited = FindBaselineLesionJsons(
        export_dir=export, min_size_mb=0, max_participants=1
    )(cache_root=tmp_path / "cache")
    assert limited.participants == ["p1"]


def test_extract_lesions(tmp_path: Path) -> None:
    json_file = write_lesion_json(tmp_path, "p1", "20220101000000", "1.0.10", LESIONS)
    outputs = ExtractLesions(
        json_file=json_file, participant="p1", timestamp="20220101000000"
    )(cache_root=tmp_path / "cache")
    assert Path(outputs.lesions).name == "p1_20220101000000_lesions.csv"
    df = pd.read_csv(outputs.lesions, dtype={"timestamp": str})
    assert list(df.columns) == [
        "uuid",
        "nevi_confidence",
        "majorAxisMM",
        "src_file",
        "participant_guid",
        "timestamp",
    ]
    assert list(df["uuid"]) == ["a", "b"]  # not filtered
    assert (df["timestamp"] == "20220101000000").all()


def test_extract_lesions_unusable(tmp_path: Path) -> None:
    old = write_lesion_json(tmp_path, "p1", "20220101000000", "1.0.9", LESIONS)
    missing_cols = write_lesion_json(
        tmp_path, "p2", "20220101000000", "1.0.10", [{"uuid": "c"}]
    )
    for json_file in (old, missing_cols):
        outputs = ExtractLesions(json_file=json_file, participant="p", timestamp="t")(
            cache_root=tmp_path / "cache"
        )
        assert outputs.lesions is None


def test_lesion_extraction_workflow(tmp_path: Path) -> None:
    export = tmp_path / "export"
    write_lesion_json(export, "p1", "20220101000000", "1.0.10", LESIONS)
    write_lesion_json(export, "p2", "20220505000000", "1.0.9", LESIONS)  # unusable
    write_lesion_json(export, "p3", "20220606000000", "1.0.11", LESIONS)

    outputs = LesionExtraction(export_dir=export, min_size_mb=0)(
        cache_root=tmp_path / "cache", worker="debug"
    )
    combined = pd.read_csv(outputs.combined)
    assert sorted(combined["participant_guid"].unique()) == ["p1", "p3"]
    assert len(combined) == 4
    assert sorted(p.name for p in Path(outputs.per_participant).iterdir()) == [
        "p1_20220101000000_lesions.csv",
        "p3_20220606000000_lesions.csv",
    ]
    assert len(pd.read_csv(outputs.manifest)) == 3


def test_find_session_lesion_json(tmp_path: Path) -> None:
    export = tmp_path / "export"
    write_lesion_json(export, "guid1", "20220101000000", "1.0.9", LESIONS)
    newest = write_lesion_json(export, "guid1", "20220101000000", "1.0.10", LESIONS)
    write_lesion_json(export, "guid1", "20230101000000", "1.0.12", LESIONS)
    outputs = FindSessionLesionJson(participant_dir=export / "guid1", min_size_mb=0)(
        cache_root=tmp_path / "cache"
    )
    assert Path(outputs.json_file) == newest
    assert outputs.participant == "guid1"
    assert outputs.timestamp == "20220101000000"


def test_session_lesion_extraction(tmp_path: Path) -> None:
    export = tmp_path / "export"
    write_lesion_json(export, "guid1", "20220101000000", "1.0.10", LESIONS)
    outputs = SessionLesionExtraction(participant_dir=export / "guid1", min_size_mb=0)(
        cache_root=tmp_path / "cache", worker="debug"
    )
    assert Path(outputs.lesions).name == "guid1_20220101000000_lesions.csv"
    df = pd.read_csv(outputs.lesions)
    assert list(df["uuid"]) == ["a", "b"]
    assert (df["participant_guid"] == "guid1").all()


def test_session_lesion_extraction_unusable(tmp_path: Path) -> None:
    export = tmp_path / "export"
    write_lesion_json(export, "guid1", "20220101000000", "1.0.9", LESIONS)
    with pytest.raises(Exception, match="re-export|old JSON version"):
        SessionLesionExtraction(participant_dir=export / "guid1", min_size_mb=0)(
            cache_root=tmp_path / "cache", worker="debug"
        )
