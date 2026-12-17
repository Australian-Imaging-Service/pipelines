# TODO

## ACEMID interim analysis

A Pydra port of the
[ACEMID-Interim-Analysis](https://github.com/Australian-Imaging-Service/ACEMID-Interim-Analysis)
scripts, by Adam Mothershaw and An Zhao, lives in two places:

- the code, in
  `src/australianimagingservice/human/skin/tbp/acemid_interim_analysis/` (see its
  README.md)
- the spec, at `specs/australian-imaging-service/human/skin/tbp/acemid-interim-analysis.yaml`,
  which has two session-level commands, `photodamage` and `lesions`

These are the outstanding issues, most important first.

### Blocking real use

- [ ] **Confirm how the dual-stream tiles were made.** The photodamage model takes
  693 x 1156 px tiles, with the colour image in the top half and a greyscale version
  in the bottom half. `script_2.py` writes colour-only tiles, and the step between the
  two isn't in the original repository. `MakeDualStreamTiles` (`inference.py`)
  assumes the greyscale half is a Pillow `"L"` conversion of the same tile. That
  fits the expected size but is unconfirmed, so the predictions can't be relied on
  until it is checked. The study's `tiles_croping.py`, which `paint_sundamage.py`
  refers to but the repository doesn't include, would settle it. Ask Adam Mothershaw,
  or whoever trained the model (Script 2's readme credits "the photodamage AI
  prepared by Zhen Yu").
- [ ] **Get the model weights.** `best.pt` and its `config.json` aren't in either
  repository, so the inference has never been run. The spec expects them as the
  `acemid-photodamage-model` build resource.
- [ ] **Find out who made the raw converters, and whether they can be
  redistributed.** `convertCR2.exe` and `WbRawToPng.exe` (with their DLLs) are
  committed to the original repository, under
  `Script 2 - Image tiling/raw_converter_v1/` and `raw_converter_v2/`. It doesn't say
  where they came from or what licence they're under. The names suggest WB360/Vectra
  tooling, but that's an inference. The spec expects them as the
  `wb360-raw-converters` build resource. If redistribution is fine, those two folders
  can be supplied as it.
- [ ] **Take the spec out of the release exclusions.** It's in the `EXCLUDED` block
  of `.github/workflows/release.yml` until the weights and converters can be supplied
  to the build. Delete its line there to start building it.

### Untested

- [ ] **Build the image.** Check that `wine64` and open3d's system libraries install
  on the `pytorch/pytorch:2.14.1-cuda12.6-cudnn9-runtime` base image, and that the
  Windows converters run under wine.
- [ ] **Run the 3D avatar code on real data.** `TextureAvatar`, `PaintSundamage` and
  `TurntableGif` (`avatar.py`) have never run, as they need open3d and a real Vectra
  session (`.tom` mesh and `calib/*.sfcm`). Only their pure helper functions are
  tested.
- [ ] **Add an end-to-end XNAT test**, like `tests/test_t1_preprocess.py`, once there's
  test data that can be shared.

### Design gaps

- [ ] **Pass the subject label into the XNAT commands.** In XNAT, the participant ID
  is taken from the name of the unzipped resource folder rather than the subject's
  GUID. It ends up in the tile names, the `patient_id` column of the predictions,
  the `participant_guid` column of the lesions and the lesion CSV's filename. The
  scores are still per session, so only those labels are wrong. The fix is to add a
  participant ID input to the workflows and have the spec fill it with the subject
  label.
- [ ] **Decide whether to expose the 3D avatar in the spec.** `PhotodamageAnalysis`
  supports it (`make_avatar`), but its outputs are optional, so check how pydra2app
  handles a sink with no output first.
- [ ] **Raise the inference data-loader workers.** The spec sets `num_workers: 0` to
  avoid running out of shared memory in containers, which is slower than the
  original's 4. More workers need a larger shared-memory allowance for the container.
- [ ] **Consider a dataset-level command** to combine the per-session lesion tables
  and predictions, as `InterimAnalysis` does locally.

### Carried over from the original scripts

- [ ] **Check the reject list.** It contains `a14B_1a`, presumably meant to be
  `a14B_a1`. It's kept as written in `DEFAULT_REJECTED_TILES` (`tiling.py`). Confirm
  with Adam Mothershaw.
- [ ] **Keep the vendored code in step.** The model (`models.py`), camera calibration
  parser (`sfcm.py`) and mesh loader (from `tom_texture.py`) are copied unmodified into
  `_vendor/`, from the original repository at commit 5072c5b. Fixes made there won't
  reach this copy automatically.
