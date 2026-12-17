# MONAI multi-channel inputs implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run the `brats_mri_segmentation` bundle from a generated spec with one XNAT source per channel (`T1c`, `T1`, `T2`, `FLAIR`), tested on a FeTS2022 case locally and then in xnat4tests.

**Architecture:** pydra-compose-monai gains an opt-in `split_channels` flag. With it, `define()` turns each multi-channel bundle input into one field per `channel_def` entry, and `MonaiTask` hands those to the bundle as one list ordered by channel index, after checking that they share a grid. The pipelines generator writes `split_channels: true` into a spec's inline `task:` when the whitelist entry asks for it. `pydra.utils.structure()` passes that key to `define()`, so pydra2app needs no change.

**Tech Stack:** Python 3.12, pydra 1.x compose API, MONAI bundles (`ConfigWorkflow`), nibabel, pytest, pydra2app/frametree-xnat, xnat4tests.

**Spec:** `docs/superpowers/specs/2026-12-17-monai-multichannel-inputs-design.md`

## Global Constraints

- Two repos. Tasks 1–5 are in `/Users/gbro5457/code/pydra-compose-monai`, on a new branch `feat/split-channels` from an up-to-date `main`. Tasks 6–8 are in `/Users/gbro5457/code/pipelines`, on `feat/monai-multichannel-inputs`.
- The keyword is `split_channels: bool = False`, everywhere: `define`, `parse_monai_spec`, `spec_fragment`, the whitelist field and the spec's inline `task:` key.
- The new `arg` attribute is `channel: int | None = None`.
- Channel order comes from `channel_def` indices, never from field declaration order.
- Geometry check: same shape, and the affine equal within `atol=1e-3`.
- The pydra-compose-monai release is `v0.3.0`; the generator's `PYDRA_COMPOSE_MONAI_REQ` becomes `">=0.3.0"`. One tag per commit (hatch-vcs). Tagging and publishing need Gary's go-ahead.
- Nothing merges to `pipelines` `main` until the xnat4tests run (Task 8) and an aicanvas run pass. A tag publishes images and production Zenodo records.
- Step-0 reference values for FeTS2022_00100 (bundle 0.5.5, CPU): Dice TC 0.954, WT 0.971, ET 0.927. The labels are {0, 1, 2, 4} and the affine equals the input's.
- On Gary's Mac, Python downloads from Hugging Face fail with `CERTIFICATE_VERIFY_FAILED`. Fix it for the shell only: `security find-certificate -a -p /Library/Keychains/System.keychain /System/Library/Keychains/SystemRootCertificates.keychain > "$TMPDIR/ca.pem"` then `export SSL_CERT_FILE="$TMPDIR/ca.pem" REQUESTS_CA_BUNDLE="$TMPDIR/ca.pem"`.

## Review Focus

1. Split fields declared in an order other than channel order must still reach the bundle in channel order. Test: `test_data_entry_orders_by_channel_not_declaration` (Task 2).
2. A launch with one channel unset must fail with an error naming the missing channel, not crash inside MONAI. Test: `test_data_entry_raises_naming_missing_channel` (Task 2).
3. Inputs with the same shape but a different affine (for example, one scan reoriented) must be rejected. Test: `test_geometry_check_rejects_affine_mismatch` (Task 3).
4. A mix of `.nii` and `.nii.gz` inputs must still be checked and accepted when the grids match. Test: `test_geometry_check_accepts_mixed_nii_and_niigz` (Task 3).
5. `split_channels=True` on a bundle with no multi-channel input, or a `channel_def` whose names become duplicate identifiers, must raise when `define` is called, not produce a silently wrong task. Tests: `test_split_channels_without_multichannel_input_raises` and `test_split_channels_rejects_colliding_names` (Task 1).

---

### Task 1: Per-channel fields from `channel_def` (pydra-compose-monai)

**Files:**
- Modify: `pydra/compose/monai/fields.py` (add `channel` to `arg`)
- Modify: `pydra/compose/monai/spec_parser.py` (`parse_monai_spec`, `spec_fragment`)
- Modify: `pydra/compose/monai/builder.py` (`define`)
- Test: `pydra/compose/monai/tests/test_spec_parser.py`, `pydra/compose/monai/tests/test_builder.py`

**Interfaces:**
- Produces: `arg.channel: int | None`; `parse_monai_spec(spec_path, split_channels: bool = False) -> tuple[dict[str, arg], dict[str, out]]`; `define(wrapped, /, ..., split_channels: bool = False)`; `spec_fragment(spec_path, split_channels: bool = False)`.
- Split fields: name = `channel_def` value made into an identifier (`re.sub(r"\W+", "_", v).strip("_")`, with `ch_` prefixed if it starts with a digit). `path` = `network_data_format/inputs/<key>`, `channel` = int index, `type` = the parent input's `_map_type(spec)`, no default (mandatory). Help: `"<channel name>: channel <i> of '<key>'. " + _input_help(spec)`. Fields are inserted in ascending channel index.

- [ ] **Step 1: Create the branch.** `git switch main && git pull --ff-only && git switch -c feat/split-channels`
- [ ] **Step 2: Write the failing tests.** Use the conftest synthetic-bundle factory, with an input `image` that has `num_channels: 4` and `channel_def: {"0": "T1c", "1": "T1", "2": "T2", "3": "FLAIR"}`.
  - `test_split_channels_creates_one_field_per_channel`: `list(inputs) == ["T1c", "T1", "T2", "FLAIR"]`; `[f.channel for f in inputs.values()] == [0, 1, 2, 3]`; every `f.path == "network_data_format/inputs/image"`.
  - `test_split_channels_off_keeps_single_image_field`: the default call gives `list(inputs) == ["image"]` and `inputs["image"].channel is None`.
  - `test_split_channels_orders_by_index_not_json_order`: with `channel_def` written in JSON as `{"2": "T2", "0": "T1c", "3": "FLAIR", "1": "T1"}`, the names come out in order T1c, T1, T2, FLAIR.
  - `test_split_channels_sanitises_names`: `{"0": "Tumor core", "1": "Whole tumor"}` gives fields `Tumor_core` and `Whole_tumor`.
  - `test_split_channels_rejects_colliding_names`: `{"0": "T1 c", "1": "T1-c"}` raises `ValueError` matching `"T1_c"`.
  - `test_split_channels_without_multichannel_input_raises`: the default single-channel bundle with `split_channels=True` raises `ValueError` matching `"no multi-channel input"`.
  - `test_define_split_channels_task_has_channel_fields` (test_builder.py): `define(bundle_dir, split_channels=True)` gives a task class whose `get_fields` includes `T1c` (channel 0) and `FLAIR` (channel 3) and no `image`.
  - `test_spec_fragment_split_channels_lists_channel_sources`: `list(spec_fragment(bundle_dir, split_channels=True)["sources"]) == ["T1c", "T1", "T2", "FLAIR"]`.
- [ ] **Step 3: Run them to check they fail.** `pytest pydra/compose/monai/tests/test_spec_parser.py pydra/compose/monai/tests/test_builder.py -k "split_channels" -v`. Expected: FAIL (unexpected keyword `split_channels`).
- [ ] **Step 4: Implement.** Add `channel` to `arg`. Add the `split_channels` keyword to `parse_monai_spec` (input loop only), thread it through `define` to `parse_monai_spec`, and through `spec_fragment`. Only inputs with `num_channels > 1` and a non-empty `channel_def` are split; others stay as they are.
- [ ] **Step 5: Run the whole suite and check it passes.** `pytest pydra/compose/monai/tests -v`. Expected: the new tests PASS, existing tests unchanged.
- [ ] **Step 6: Commit.** `git commit -am "feat: split multi-channel bundle inputs into per-channel fields"`, with the Co-Authored-By trailer.

### Task 2: Pass split fields to the bundle as an ordered list (pydra-compose-monai)

**Files:**
- Modify: `pydra/compose/monai/task.py` (`MonaiTask._build_data_entry`, `_first_input_stem`)
- Test: `pydra/compose/monai/tests/test_task.py`

**Interfaces:**
- Consumes: `arg.channel` from Task 1.
- Produces: `_build_data_entry(bundle_dir, task) -> dict[str, str | list[str]]`. For each bundle key fed by split fields (key = last segment of `field.path`), the value is `[str(path) for each field in ascending channel]`. Single-value fields behave exactly as today, including the single-input `image_key` binding, which applies only when there are no split fields.

- [ ] **Step 1: Write the failing tests.**
  - `test_data_entry_lists_split_channels_under_bundle_key`: four set split fields give `{"image": [t1c, t1, t2, flair]}` (as `str`), with no `T1c`/`T1` keys.
  - `test_data_entry_orders_by_channel_not_declaration`: take `parse_monai_spec(bundle_dir, split_channels=True)`, reorder the inputs dict to FLAIR, T1, T2, T1c (channels 3, 1, 2, 0), add the `bundle` arg, and build the class with `build_task_class(MonaiTask, MonaiOutputs, ...)` as `define` does. Don't use `define(..., inputs=...)`, which only works after Task 4. The list is still in channel order.
  - `test_data_entry_raises_naming_missing_channel`: with `T2` unset, a `ValueError` matches `"T2"` and `"image"`.
  - `test_first_input_stem_with_split_channels_uses_channel_zero`: the stem is that of the `T1c` file. MONAI names the output after the first list element, as step 0 showed (`<t1ce>_seg.nii.gz`).
- [ ] **Step 2: Run them to check they fail.** `pytest pydra/compose/monai/tests/test_task.py -k "split or channel" -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the grouping in `_build_data_entry`. A missing channel raises `ValueError(f"'{key}' needs channel {i} ('{name}') but it was not set")`. In `_first_input_stem`, choose the field with `channel == 0` when split fields exist, otherwise keep the current behaviour.
- [ ] **Step 4: Run the whole suite and check it passes.** `pytest pydra/compose/monai/tests -v`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -am "feat: pass split channel inputs to the bundle as an ordered list"`

### Task 3: Check that channels share a grid before inference (pydra-compose-monai)

**Files:**
- Modify: `pydra/compose/monai/task.py` (new module-level `_check_channel_geometry`, called from `MonaiTask._run` before `_build_workflow`)
- Test: `pydra/compose/monai/tests/test_task.py`

**Interfaces:**
- Produces: `_check_channel_geometry(data_entry: dict[str, ty.Any], atol: float = 1e-3) -> None`. It runs only on list-valued entries. It loads each file's header with `nibabel.load` and compares `shape` and `affine` with the first file. On a mismatch it raises `ValueError` naming the key, both file names, and which property differs. A file nibabel can't open logs a warning and skips the check for that key; MONAI may read formats nibabel can't.
- `_run` calls it with `self._build_data_entry(bundle_dir, job.task)`. Don't call it inside `_build_data_entry`: that is also used for output resolution, which must not touch the input files.

- [ ] **Step 1: Write the failing tests.** Write small NIfTIs (8×8×8) with nibabel into `tmp_path`.
  - `test_geometry_check_accepts_matching_grids`: no exception.
  - `test_geometry_check_rejects_shape_mismatch`: one file 8×8×7, so `ValueError` matches `"shape"`.
  - `test_geometry_check_rejects_affine_mismatch`: same shape, one affine flipped in x (`np.diag([-1, 1, 1, 1])`), so `ValueError` matches `"affine"`.
  - `test_geometry_check_tolerates_float_noise`: affine offset by `1e-5`, no exception.
  - `test_geometry_check_accepts_mixed_nii_and_niigz`: two `.nii` and two `.nii.gz` on the same grid, no exception.
  - `test_run_checks_geometry_before_building_workflow`: monkeypatch `_build_workflow` to fail if called. Run with mismatched inputs and assert the `ValueError` comes from the geometry check.
- [ ] **Step 2: Run them to check they fail.** `pytest pydra/compose/monai/tests/test_task.py -k geometry -v`. Expected: FAIL (`_check_channel_geometry` is not defined).
- [ ] **Step 3: Implement** `_check_channel_geometry` and the call in `_run`.
- [ ] **Step 4: Run the whole suite and check it passes.** `pytest pydra/compose/monai/tests -v`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -am "feat: check split channel inputs share a grid before inference"`

### Task 4: Keep split fields through serialisation (pydra-compose-monai)

**Files:**
- Modify: `pydra/compose/monai/builder.py` (`define`)
- Test: `pydra/compose/monai/tests/test_builder.py`

**Interfaces:**
- Produces: when `define` is given a bundle path **and** explicit `inputs`/`outputs` (as `structure(unstructure(cls))` supplies), the explicit fields replace the parsed ones. Dict values become `arg(name=k, **v)` / `out(name=k, **v)`. The `bundle` base field is still added, defaulting to the bundle root. Without explicit fields, behaviour is unchanged.

- [ ] **Step 1: Write the failing tests.**
  - `test_split_channels_survives_unstructure_structure`: `cls = define(bundle_dir, split_channels=True)`, then `cls2 = structure(unstructure(cls))`. `cls2` has fields T1c…FLAIR with channels 0…3 and paths unchanged.
  - `test_inline_task_dict_with_split_channels_structures`: `structure({"type": "monai", "bundle": str(bundle_dir), "split_channels": True})` gives a class with a `T1c` field. This is exactly what pydra2app does with the generated `task:` block.
- [ ] **Step 2: Run them to check they fail.** `pytest pydra/compose/monai/tests/test_builder.py -k "structure" -v`. Expected: the first FAILS (the round trip comes back with `image`); the second may already pass.
- [ ] **Step 3: Implement** the explicit-fields branch in `define`'s `make()`.
- [ ] **Step 4: Run the whole suite and check it passes.** `pytest pydra/compose/monai/tests -v`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -am "fix: honour explicit fields for bundle-path tasks so split channels round-trip"`

### Task 5: Real-bundle check on the FeTS case (pydra-compose-monai)

**Files:**
- Test: `pydra/compose/monai/tests/test_integration.py` (new test, skipped unless both env vars are set)

**Interfaces:**
- Consumes: everything from Tasks 1–4.
- Env vars: `BRATS_BUNDLE_DIR` (an unpacked `brats_mri_segmentation` 0.5.5) and `FETS_CASE_DIR` (`/Users/gbro5457/Downloads/SNAC/test_data/MRI-BRAIN/FeTS2022_TrainingData/FeTS2022_00100`).

- [ ] **Step 1: Stage the bundle.** Download `brats_mri_segmentation` 0.5.5 with `monai.bundle.download` (applying the SSL workaround from Global Constraints if needed) into a scratch directory, and export `BRATS_BUNDLE_DIR`.
- [ ] **Step 2: Write the test** `test_brats_split_channels_on_fets_case`. Build `define(BRATS_BUNDLE_DIR, split_channels=True)` with T1c/T1/T2/FLAIR set to `*_t1ce`, `*_t1`, `*_t2` and `*_flair.nii.gz`, then run it on CPU with `num_workers` left as the bundle sets it, under a `__main__` guard if spawning. Assert: the output `pred` exists; its labels are a subset of {0, 1, 2, 4}; its affine equals the t1ce affine; and Dice against `*_seg.nii.gz` is TC ≥ 0.95, WT ≥ 0.97, ET ≥ 0.92 (step 0 gave 0.954 / 0.971 / 0.927).
- [ ] **Step 3: Run it.** `BRATS_BUNDLE_DIR=... FETS_CASE_DIR=... pytest pydra/compose/monai/tests/test_integration.py -k fets -v`. Expected: PASS in under about 2 minutes on CPU.
- [ ] **Step 4: Commit.** `git commit -am "test: run brats bundle with split channels on a FeTS case"`
- [ ] **Step 5: Stop for Gary.** Ask whether to push the branch, open a PR, and (after merge) tag `v0.3.0`. Tasks 6–7 can go ahead against a local editable install of this branch meanwhile; Task 8's image needs either the release or `--use-local-packages`.

### Task 6: `split_channels` in the whitelist and generator (pipelines)

**Files:**
- Modify: `scripts/monai_specs.py`: add `WhitelistEntry.split_channels: bool = False` (parsed from `cfg.get("split_channels", False)`, with a `ValueError` if it isn't a bool). `generate_spec` calls `spec_fragment(bundle_dir, split_channels=entry.split_channels)` and adds `"split_channels": True` to `command["task"]` only when it's set. Set `PYDRA_COMPOSE_MONAI_REQ = ">=0.3.0"`. Add a commented `split_channels:` line to the whitelist template near line 646.
- Modify: the `scripts/monai_whitelist.yaml` header comment, to document the field in one or two lines.
- Test: `tests/test_monai_specs.py`

**Interfaces:**
- Consumes: `spec_fragment(spec_path, split_channels=...)` from Task 1. The existing tests monkeypatch `scripts.monai_specs.spec_fragment`, so stubs must accept the new keyword.

- [ ] **Step 1: Write the failing tests.**
  - `test_whitelist_parses_split_channels`: an entry with `split_channels: true` gives `entry.split_channels is True`; without it, `False`.
  - `test_whitelist_rejects_non_bool_split_channels`: `split_channels: "yes"` raises `ValueError`.
  - `test_generate_spec_writes_split_channels_into_task`: with a stubbed `spec_fragment` that records its kwargs, the spec's `commands[...]["task"] == {"type": "monai", "bundle": ..., "split_channels": True}` and the stub was called with `split_channels=True`.
  - `test_generate_spec_omits_split_channels_by_default`: no `split_channels` key in `task`.
  - Extend `test_generated_spec_loads_as_xnatapp` (or add `..._with_split_channels`): a generated spec with `split_channels: true` still loads through pydra2app on the build host (the task is deferred).
- [ ] **Step 2: Run them to check they fail.** `pytest tests/test_monai_specs.py -k split_channels -v`. Expected: FAIL.
- [ ] **Step 3: Implement** as described under Files. Update existing `spec_fragment` stubs to `lambda path, split_channels=False: ...` where needed.
- [ ] **Step 4: Run the whole MONAI suite and check it passes.** `pytest tests/test_monai_specs.py -v`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -am "feat(monai): whitelist split_channels for multi-channel bundles"`

### Task 7: BraTS whitelist entry and generated spec (pipelines)

**Files:**
- Modify: `scripts/monai_whitelist.yaml`
- Create (generated): `specs/australian-imaging-service/human/neuro/mri/monai-brats-segmentation.yaml`

- [ ] **Step 1: Check the licence.** Read the bundle's `LICENSE` and `docs/data_license.txt`. If the data licence restricts use beyond the Apache-2.0 code licence, stop and ask Gary what `license:` should say.
- [ ] **Step 2: Add the entry** exactly as in the design (version `"0.5.5"`, `human`/`neuro`/`mri`, `pipeline_name: brats-segmentation`, `license: apache-2.0`, `split_channels: true`, `package_overrides: {pytorch-ignite: ">=0.5"}`), with a short comment explaining `split_channels`, as wholeBody's entry does.
- [ ] **Step 3: Generate.** Run `python -m scripts.monai_specs sync` (with the SSL workaround if needed) against a local editable install of pydra-compose-monai `feat/split-channels`. Expected: the new spec file is written, and `git diff` on the wholeBody spec shows only the `pydra-compose-monai` requirement change.
- [ ] **Step 4: Inspect the spec.** The `task` has `split_channels: true`; the sources are `T1c`, `T1`, `T2`, `FLAIR`; the sink is `pred`; the resources include `/monai-bundles/brats_mri_segmentation`.
- [ ] **Step 5: Commit.** `git add scripts/monai_whitelist.yaml specs/ && git commit -m "feat(monai): add brats_mri_segmentation with split channels"`. **Do not push or merge.**

### Task 8: End to end in xnat4tests (pipelines, manual and slow)

**Files:**
- Create: `tests/test_monai_brats_xnat.py`, marked `@pytest.mark.skipif(not os.environ.get("FETS_CASE_DIR"), ...)`, following the pattern in `tests/test_phi_finder.py`.

**Interfaces:**
- Consumes: the generated spec from Task 7; `conftest.upload_test_dataset_to_xnat(project_id, source_data_dir, xnat_connect)` (scan type comes from each directory's name); `pydra2app.xnat.deploy.install_cs_command` and `launch_cs_command`.

- [ ] **Step 1: Write the test.**
  1. Stage `tmp/t1ce/NIFTI/…_t1ce.nii.gz` and likewise for t1, t2 and flair from `FETS_CASE_DIR`, then upload them as project `brats_fets`.
  2. Run `fetch-resources --resources-dir ./resources`, then `make xnat <spec> --spec-root ./specs --registry ghcr.io --for-localhost --use-local-packages --resources-dir ./resources --source-package ./src --raise-errors`.
  3. Install the command, then launch it with inputs `T1c="t1ce"`, `T1="t1"`, `T2="t2"`, `FLAIR="flair"`, and wait for completion.
  4. Download the session's output resource. Assert labels ⊆ {0, 1, 2, 4} and Dice against the case's `_seg` file: TC ≥ 0.95, WT ≥ 0.97, ET ≥ 0.92.
  5. Record the resource name the output landed under. This settles whether the generator's sink `path` (`monai/brats_mri_segmentation/pred`) is honoured or ignored.
- [ ] **Step 2: Get Gary's go-ahead, then run it.** It needs Docker Desktop running (`/usr/local/bin/docker`), a large image pull, and amd64 emulation on Apple Silicon. Command: `FETS_CASE_DIR=... pytest tests/test_monai_brats_xnat.py -v -s`. Expected: PASS. If launch input names or scan matching differ from the above, adjust the launch inputs, not the spec.
- [ ] **Step 3: Commit.** `git add tests/test_monai_brats_xnat.py && git commit -m "test(monai): run brats on a FeTS case in xnat4tests"`
- [ ] **Step 4: Report to Gary.** Report the results, the observed sink resource name, and whether the `datatype`/`path` keys are ignored. Draft (don't file) the separate issue for that bug using the conventions in memory (`S4`, type Task, AIS Master Project). Next comes the aicanvas run, which Gary does or approves.
