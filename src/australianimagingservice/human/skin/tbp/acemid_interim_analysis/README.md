# ACEMID interim analysis

A Pydra port of the
[ACEMID-Interim-Analysis](https://github.com/Australian-Imaging-Service/ACEMID-Interim-Analysis)
scripts, written by Adam Mothershaw and An Zhao. They run on a cleansed export of
Vectra WB360 total-body photography. They tabulate the lesions detected at each
participant's baseline visit, and predict photodamage (sun damage) and pigmentation
from tiles of the baseline photos. They can also paint the predictions onto the
participant's 3D avatar.

| Original | Ported to |
|---|---|
| `Script 1 - JSON Processing/interim_study_s1.py` | `lesions.py`: `LesionExtraction` |
| `Script 2 - Image tiling/script_2.py` | `tiling.py`: `TilePreparation` |
| `src/run_inference.py`, `src/models.py` | `inference.py`, `_vendor/photodamage_models.py` |
| `src/texture_avatar.py`, `src/paint_sundamage.py`, `src/turntable_gif.py`, `scripts/make_avatar.sh` | `avatar.py`: `AvatarVisualisation` |
| `src/sfcm.py`, `load_tom_mesh()` of `src/tom_texture.py` | `_vendor/sfcm.py`, `_vendor/tom.py` |

The modules in `_vendor/` are copied unmodified, so the model and the camera geometry
match those the study's results came from. The optional full-resolution atlas tools
(`bake_atlas.py`, `fix_glb_material.py`, `bake_vertexcolor.py`,
`render_atlas_flat.py`, `tom_parse.py`) weren't part of the analysis, so they aren't
ported.

## Input layout

```
<export_dir>/
  <participant GUID>/
    <timestamp>/                     # one folder per visit
      <prefix>_<camera>B.CR2         # "B" view raw photos (or .CR3), 44+ at baseline
      <session>.tom, calib/*.sfcm,   # only needed for the 3D avatar
      <camera>B.jpg
      analysis/lesion_data_<X.Y.Z>.json
```

## Workflows

| Workflow | Runs on | Outputs |
|---|---|---|
| `InterimAnalysis` | the whole export | `lesions`, `per_participant_lesions`, `per_tile`, `per_patient` |
| `LesionExtraction` | the whole export | `combined`, `per_participant`, `manifest` |
| `SessionLesionExtraction` | one participant folder | `lesions` |
| `PhotodamageAnalysis` | one participant folder | `tiles_dir`, `qc_report`, `per_tile`, `per_patient`, and, with `make_avatar`, `sundamage_panel`, `sundamage_turntable`, `raw_turntable`, `sundamage_avatar` |
| `TilePreparation` | one participant folder | `tiles_dir`, `qc_report`, `converted_images`, `capture_dir`, `participant` |
| `AvatarVisualisation` | one session folder and its predictions | avatars (`.glb`), views, report panel, turntable GIFs, `vertex_severity` |

```mermaid
flowchart TD
    export[/export_dir/] --> find_json[FindBaselineLesionJsons]
    find_json -->|split per participant| extract[ExtractLesions]
    extract -->|combine| combine[CombineLesions]
    combine --> lesions[/filtered_lesions.csv/]

    export --> list[ListParticipants]
    list -->|split per participant| capture

    subgraph PhotodamageAnalysis
        capture[FindBaselineCapture] --> raws[ListRawImages]
        raws -->|split per photo| convert[ConvertRawImage]
        convert --> tile[TileImage]
        tile --> qc[QcTiles]
        qc -->|combine| collate[CollateTiles]
        collate --> dual[MakeDualStreamTiles]
        dual --> predict[PredictPhotodamage]
        predict --> aggregate[AggregatePatientSeverity]
        predict -.->|make_avatar| avatar[AvatarVisualisation]
        capture -.-> avatar
    end

    predict -->|combine| concat[ConcatenateCsvs]
    concat --> per_tile[/per_tile_predictions.csv/]
    concat --> agg_all[AggregatePatientSeverity]
    agg_all --> per_patient[/per_patient_severity.csv/]
```

Participants run in parallel, and so do the photos within each one, as the
conversion, tiling and QC of each photo is a separate node. Inference runs once per
participant, so that it can batch tiles on the GPU. In `AvatarVisualisation`, the raw
and sun-damage branches run in parallel.

## Tasks

| Task | What it does |
|---|---|
| `FindBaselineLesionJsons` | Finds `analysis/lesion_data*.json` files over `min_size_mb` (default 1). For each participant it picks the earliest visit and the highest JSON version, and writes `baseline_json_list.csv` |
| `FindSessionLesionJson` | The same selection for one participant folder |
| `ExtractLesions` | Turns one JSON's `root.children` into `<participant>_<timestamp>_lesions.csv`, dropping the `img*` and `boundary` columns. Returns None for v1.0.9 JSONs (re-export them from Vectra) or JSONs without the required columns, or raises an error if `error_if_unusable` is set (as `SessionLesionExtraction` does) |
| `CombineLesions` | Concatenates the lesion tables into `filtered_lesions.csv`. Despite its name, nothing is filtered, as in the original |
| `FindBaselineCapture` | Picks the alphabetically first visit folder with at least `min_raw_files` (default 44) Canon raw files |
| `ListRawImages` | Lists the `*B.CR2`/`*B.CR3` photos. Detects the raw type and reads the camera model from the EXIF |
| `ConvertRawImage` | Converts a raw photo to PNG with `convertCR2.exe` (EOS Rebel T6 and 6D) or `WbRawToPng.exe` (other cameras), then rotates it to portrait |
| `TileImage` | Cuts an image into 5 x 9 JPEG tiles, `<stem>_a1.jpg` ... `<stem>_e9.jpg` |
| `QcTiles` | Rejects tiles on the fixed reject list and tiles with less than 33% skin pixels (HSV and YCbCr thresholds) |
| `CollateTiles` | Puts the tiles that passed in `<participant>/` and those that failed in `<participant>/QC_FAIL/`, and writes the QC report |
| `MakeDualStreamTiles` | Stacks each colour tile above a greyscale copy of itself, the 693 x 1156 input the model expects (see the open questions below) |
| `PredictPhotodamage` | Runs the DermLIP MTL v4 model, writing `per_tile_predictions.csv` |
| `AggregatePatientSeverity` | Writes `per_patient_severity.csv`, with `severity_score = P(moderate) + 2 P(severe)` averaged over each patient's tiles |
| `ConcatenateCsvs` | Concatenates CSVs |
| `TextureAvatar` | Colours the `.tom` mesh from the `*B.jpg` photos |
| `PaintSundamage` | Colours the mesh by the predicted severity of the tile each vertex projects into, and renders the four views and report panel |
| `TurntableGif` | Renders a 360 deg GIF of a vertex-coloured mesh |

The parameters and outputs of each task are documented in its docstring.

## Running

Install the package with its `acemid` extra (`pip install './src[acemid]'`). Off
Windows, install [wine](https://www.winehq.org) to run the WB360 raw converters. You
also need the converters (`raw_converter_v1/convertCR2.exe` and
`raw_converter_v2/WbRawToPng.exe`, with their DLLs) and the model weights (`best.pt`
and `config.json`). Neither is distributed with this package.

```python
from pydra.engine.submitter import Submitter
from australianimagingservice.human.skin.tbp.acemid_interim_analysis import (
    InterimAnalysis,
)

wf = InterimAnalysis(
    export_dir="/data/acemid/cleansed_export",
    checkpoint="/models/photodamage-dermlip-mtl-v4/best.pt",
    converter_v1="/opt/wb360/raw_converter_v1/convertCR2.exe",
    converter_v2="/opt/wb360/raw_converter_v2/WbRawToPng.exe",
    use_wine=True,
    max_participants=3,  # drop to process the whole export
)
with Submitter(worker="cf", cache_root="/scratch/acemid-cache") as sub:
    result = sub(wf)
print(result.outputs)
```

The cache means a re-run skips the conversions, tiles and QC it has already done.
This replaces the original scripts' "skip PNGs that already exist" logic.

## Changes from the original scripts

- Hard-coded paths and `test_mode` are now inputs (`max_participants` replaces
  `test_mode`).
- Outputs are written to each task's cache directory and returned, not to fixed
  folders.
- The newest lesion JSON is chosen by numeric version, not by filename. The original
  sorted `lesion_data_1.0.9` after `lesion_data_1.0.10`, so it would pick the
  unusable v1.0.9 file when both were present.
- The skin check is vectorised with numpy. A test checks that it gives the same result
  as the original per-pixel loop.
- A participant without a baseline capture is skipped by `ListParticipants`, with a
  warning, as before. In `PhotodamageAnalysis` on its own, it is an error.
- The reject list is kept as is, including `a14B_1a`, which is presumably meant to be
  `a14B_a1`.

## Open questions

- **Dual-stream tiles.** `run_inference.py` expects tiles with the colour image on top
  and a greyscale version below. However, `script_2.py` writes colour-only tiles, and
  the step between them isn't in the repository. `MakeDualStreamTiles` assumes the
  greyscale half is a Pillow `"L"` conversion of the same tile. That matches the
  expected 693 x 1156 size, but check it with the model's authors before relying on
  the predictions.
- **Model weights and raw converters.** The pipeline needs both but can't distribute
  them, and the converters are Windows executables.
- **XNAT.** The spec
  (`specs/australian-imaging-service/human/skin/tbp/acemid-interim-analysis.yaml`)
  has two commands, `photodamage` (`PhotodamageAnalysis`) and `lesions`
  (`SessionLesionExtraction`). Both run on each session's zipped Vectra export
  resource, which is converted to a directory automatically. The image expects the
  weights and converters as build resources (`--resources-dir`). Until they can be
  supplied, the spec is in the release workflow's `EXCLUDED` list.
