# MONAI multi-channel inputs (BraTS on FeTS2022): design

Date: 2026-12-17. Status: draft for approval.

## Intent

Run the MONAI Model Zoo bundle `brats_mri_segmentation` as an XNAT pipeline on the
FeTS2022 sessions in the `aicanvas` project. The spec should be generated from the
whitelist like `wholeBody_ct_segmentation`, not written by hand, because the repo
owner wants as much as possible automated. This is the first MONAI pipeline run end
to end through XNAT (#498).

The bundle takes one 4-channel input, while XNAT holds one scan per sequence. The
work is to let a generated spec take one source per channel and give them to the
bundle in the right order.

## Goals, non-goals, anti-goals

Goals:

- A generated spec with four sources (`T1c`, `T1`, `T2`, `FLAIR`) that runs the
  bundle's own `inference.json` and writes its label map back to the session.
- Behaviour that other multi-channel bundles can reuse, switched on from the whitelist.
- A run fails loudly when the four inputs don't share a grid.

Non-goals (for now):

- Clinical preprocessing (registration, resampling, skull-stripping). That will be a
  separate pipeline whose outputs this one reads (see "Later").
- A Dice evaluation step in the repo. Evaluation on FeTS stays an offline script.
- Default scan-type matching. The user picks the scan for each input at launch.

Anti-goals:

- Silent channel-order errors. With T1c and T1 swapped, step 0 still gave WT Dice
  0.93 but ET Dice 0.08. Channel order must come from the bundle's `channel_def`,
  never from the order fields happen to be declared in.
- Hand-written specs or workflows for a model that the generator can describe.

## What we know (verified 2026-12-17)

Bundle (v0.5.5, Hugging Face revision `a2fa482`):

- `network_data_format.inputs.image.channel_def` = `{0: T1c, 1: T1, 2: T2, 3: FLAIR}`.
- `image` must be a **list of four files** in that order. `LoadImaged` stacks the
  list channel-first. A pre-stacked 4D NIfTI would load channel-last, because the
  inference config has no `EnsureChannelFirstd`.
- The bundle's postprocessing already writes a uint8 label map with labels 0/1/2/4
  (4 = ET, 1 = TC minus ET, 2 = WT minus TC), on the input grid. This is the same
  convention as the FeTS `SEGMENTATION` resource. No postprocessing step is needed.
- Step 0 (the bundle run by hand on FeTS2022_00100, CPU, 27 s): Dice TC 0.954,
  WT 0.971, ET 0.927. This is above the bundle's own validation scores, which fits
  the training-overlap concern (BraTS 2018), but isn't proof of it.
- The run worked with pytorch-ignite 0.5.4, so the `>=0.5` override used for wholeBody works.

Toolchain:

- `pydra.utils.structure()` calls `define(bundle, **rest_of_task_dict)`. So any extra
  key in the spec's inline `task:` reaches `pydra.compose.monai.define` as a keyword
  argument, with no pydra2app change.
- Inside the image, `define(bundle_path)` builds fields from `metadata.json` alone.
  This gives a single `image` field, and `inputs=` is ignored for a bundle path.
  Spec sources are matched to task fields by name (`_input_fields[source.field]`),
  so the per-channel fields must be created by pydra-compose-monai itself.
- `MonaiTask._build_data_entry` passes each value through `str(val)`, so a list can't
  reach the bundle today.
- `_first_input_stem` uses the first input field. MONAI names the output after the
  first file in the list (step 0 wrote `<t1ce>_seg.nii.gz`). So output lookup works
  as long as fields are in channel order.
- frametree-xnat lists session-level resources, derived ones included, as row entries.
  Column matching supports derived entries (`name@dataset` or `name@*`). So a later
  preprocessing pipeline's outputs can feed this pipeline's sources. This is
  supported in code but not tested end to end.

Found on the way (separate bug, affects wholeBody too): pydra2app's
`ContainerCommandSource.fromdict` and `ContainerCommandSink.fromdict` read `type`,
`field`, `help` (and `row_frequency`) and ignore any other key. The generator writes
`datatype:` and `path:`, so `medimage/nifti-gz+convertible-to` (PR #545) and the sink
paths `monai/<model>/pred` probably have no effect. To be confirmed and fixed in its
own issue. It doesn't block BraTS on FeTS, because the scans are already NIfTI.

## Approaches considered

- **A. Hand-written spec and pydra workflow** (validate, then run the bundle). Gives a
  place for custom steps, but adds hand-written setup and needs `fetch_resources`
  changes for a spec that isn't generated. Rejected, because the repo owner wants
  automation, and clinical preprocessing will be a separate pipeline anyway.
- **B. Generic multi-channel support in pydra-compose-monai, opt-in from the
  whitelist** (chosen). The spec stays generated, and release, `fetch-resources` and
  Zenodo validation work unchanged.
- **C. Detect multi-channel bundles automatically from metadata.** Rejected: whether a
  bundle wants a list of files or one 4D file depends on its preprocessing, which
  metadata doesn't describe.

## Design

### pydra-compose-monai

1. `define(bundle, /, ..., split_channels: bool = False)`. When true, every
   `network_data_format` input with `num_channels > 1` and a `channel_def` becomes
   one input field per channel. Fields are named from `channel_def`, made into valid
   identifiers (`T1c`, `T1`, `T2`, `FLAIR`; something like `Tumor core` would become
   `Tumor_core`), and declared in channel order. If `split_channels` is set and no
   input qualifies, `define` raises an error rather than doing nothing.
2. `fields.arg` gains `channel: int | None = None`. Each split field carries the
   bundle key it feeds in `path` (`network_data_format/inputs/image`, as now) and its
   index in `channel`. All split fields are mandatory.
3. `MonaiTask._build_data_entry` groups the set fields by bundle key (the last segment
   of `path`). For a key fed by split fields, it passes a list of paths ordered by
   `channel`, not by field order. Single-value inputs behave as today.
4. Before the bundle runs, for each list-valued key, the task loads the NIfTI headers
   (nibabel) and requires the same shape and the same affine (`atol=1e-3`). Otherwise
   it raises an error naming the inputs that differ.
5. `spec_fragment(spec_path, split_channels=False)` passes the flag through, so the
   generated `sources` list the per-channel fields.
6. `split_channels` must survive serialisation. On the build host the bundle path
   doesn't exist, so pydra2app defers the task and keeps the raw `task:` dict, which
   includes the key. A test must also cover `unstructure` then `structure` of a
   resolved task class, so the flag isn't lost if pydra2app re-serialises it inside
   the image.
7. Release as v0.3.0. Follow the hatch-vcs rule: one tag per commit.

### pipelines

8. Whitelist entries gain an optional `split_channels: true`. When set, the generator
   writes `split_channels: true` into the spec's inline `task:` and calls
   `spec_fragment(..., split_channels=True)`. Existing specs don't change.
   `PYDRA_COMPOSE_MONAI_REQ` becomes `>=0.3.0`. That regenerates the wholeBody spec
   too, harmlessly, because sync regenerates every approved spec and writes only on diff.
9. The new whitelist entry:

   ```yaml
   brats_mri_segmentation:
     version: "0.5.5"
     species: human
     anatomy: neuro
     technique: mri
     pipeline_name: brats-segmentation
     license: apache-2.0     # bundle LICENSE; also check docs/data_license.txt (BraTS data terms)
     split_channels: true
     package_overrides:
       pytorch-ignite: ">=0.5"
   ```

   This gives `specs/australian-imaging-service/human/neuro/mri/monai-brats-segmentation.yaml`.

### Testing

- pydra-compose-monai unit tests: field creation from `channel_def`, the error when
  nothing qualifies, list ordering by `channel` (deliberately declared out of order),
  shape and affine mismatch errors, output-stem lookup with a list input, and the
  serialisation round trip.
- Local run: `MonaiTask` on FeTS2022_00100 must reproduce the step-0 output voxel for voxel.
- Generator tests for `split_channels` in `tests/test_monai_specs.py`.
- Local XNAT (xnat4tests): build the image, upload FeTS2022_00100 to an xnat4tests
  instance using the existing `conftest.py` fixtures, then install and launch the
  command with `pydra2app.xnat.deploy.install_and_launch_xnat_cs_command`. This
  checks that the deferred task resolves inside the image with fields matching the
  sources, that inputs match the FeTS scans, and that the label map is written back.
  It also settles the `datatype`/`path` question above. Mark the test as slow and
  run it by hand; it's too heavy for CI. On Apple Silicon the MONAI image probably
  runs under amd64 emulation, which is slower but fine for one case.
- aicanvas: install the image, run on a few FeTS sessions, and compare with
  `SEGMENTATION` offline. Nothing merges to `main` until this works, because a tag
  publishes the pipeline.

## Later

- Clinical preprocessing as its own pipeline. It would co-register to SRI24 at 1 mm and
  skull-strip, using the BraTS/FeTS reference tooling, then write derived resources
  that this pipeline's sources read. Test it on raw clinical data (for example MSBIR).
- Check FeTS IDs against the BraTS 2018 cases before treating FeTS Dice as accuracy.

## Calls made in this design (check these)

- The keyword is named `split_channels`, and it is a whitelist field rather than
  detected automatically.
- Field names come from `channel_def`, so XNAT inputs are named `T1c`, `T1`, `T2` and `FLAIR`.
- The geometry tolerance is `atol=1e-3` on the affine. Spacing isn't checked, because
  metadata states it only as free text.
- Placement is `human/neuro/mri/`, with `pipeline_name: brats-segmentation`.
- The `datatype`/`path` bug is handled as a separate issue, not in this change.
