---
title: "Deploying the reconciler"
weight: 10
owner: "James"
---

Run the reconciler at each AIS node to install and update pipeline commands in
XNAT Container Service. It does not execute analyses or configure the container
execution cluster.

## Prerequisites

- XNAT with Container Service and an administrator or Container Service manager
  account. Registering [dynamic assessor types](dynamic-assessor-types.md) requires
  a site administrator.
- Network access to GitHub release assets and the reconciler image in GHCR.
  The Container Service execution environment also needs access to pipeline images.
- An approved reconciler image tag from the
  [pipelines releases](https://github.com/Australian-Imaging-Service/pipelines/releases).

## Select pipelines

Create `reconciler.yaml`:

```yaml
include:
  - human.*.mri.*
exclude:
  - human.neuro.mri.func.fmriprep
enablement: approval
```

Patterns match the whole [pipeline ID](../../developers/reference/pipeline-naming.md),
are case-sensitive, and `*` also matches `.`. Exclusions take precedence. Excluded
pipelines are left untouched, including previously installed commands.

| Mode | Behavior |
| --- | --- |
| `approval` (default) | Install new commands disabled; preserve existing enablement on updates. |
| `auto` | Ensure selected commands are enabled site-wide on every run. |

In `auto` mode, manually disabled commands are enabled again. To block one,
exclude its pipeline before disabling it in XNAT. Project owners must still
enable commands for their projects in either mode.

Without a config, all pipelines are selected in `approval` mode.

## Run once

From the directory containing `reconciler.yaml`, set `RECONCILER_IMAGE` to an
approved release tag, replace the example host and username, then run:

```bash
export RECONCILER_IMAGE="ghcr.io/australian-imaging-service/pipelines-reconciler:<tag>"
export XNAT_HOST="https://xnat.example.org"
export XNAT_USER="reconciler-service-account"
printf 'XNAT password: '
read -r -s XNAT_PASS
printf '\n'
export XNAT_PASS

docker run --rm \
  -e XNAT_HOST -e XNAT_USER -e XNAT_PASS \
  -v "$PWD/reconciler.yaml:/config/reconciler.yaml:ro" \
  -e PIPELINE_RECONCILER_CONFIG=/config/reconciler.yaml \
  "$RECONCILER_IMAGE"
```

The image runs as UID 1000 and exits after one reconciliation. By default it reads
the latest release's catalogue. To select a specific release, add
`-e PIPELINE_CATALOGUE_URL=https://github.com/Australian-Imaging-Service/pipelines/releases/download/<release>/pipeline-release.json`
to the Docker command. The catalogue release and reconciler image tag are
independent.

## Schedule and monitor

Use the site's scheduler to run the same configuration periodically. In Kubernetes,
use a CronJob with `concurrencyPolicy: Forbid`, a Secret for credentials, a ConfigMap
for configuration, and non-root execution. Select the interval with the site
operator; no polling loop is built into the image. See
[Configuring Kubernetes](configuring-kubernetes.md) for the separate execution-cluster
setup.

Each pipeline reports `installed`, `updated`, `unchanged` or `failed`:

```text
human.neuro.mri.anat.t1w-preprocess: installed (installed=1, updated=0, unchanged=0, enabled=1)
```

`enabled` counts commands enabled by that run, not all enabled commands. A failed
pipeline produces a nonzero exit; other commands may already have been changed.
Retain logs and alert on failures.

| Problem | Action |
| --- | --- |
| Invalid config or unmatched pattern | Check YAML keys and current pipeline IDs. Invalid config stops before XNAT is contacted; unmatched patterns produce warnings. |
| Authentication or download failure | Check credentials, permissions, network access and release asset availability. |
| Checksum error | Report the release asset mismatch to pipeline maintainers; do not bypass verification. |
| Duplicate installed command names | Ask an XNAT administrator to resolve the duplicates before retrying. |

Updates preserve site and project enablement. Nothing is deleted: removed or
renamed pipelines can leave old commands installed. Disable or remove superseded
commands only after checking their replacements. After correcting a failure,
rerun reconciliation; already matching commands are left unchanged.

For CLI options, see
[pydra2app-xnat](https://github.com/ArcanaFramework/pydra2app-xnat#reconcile-xnat-pipelines).
