---
title: "Enabling dynamic assessor types"
weight: 30
draft: true
owner: "James"
---

Enable assessor storage when installing a pipeline that declares
`assessor_outputs: true`.

> This guide requires the
> [pydra2app-xnat assessor implementation](https://github.com/ArcanaFramework/pydra2app-xnat/blob/issue72-dynamic-assessors/README.md#pipeline-assessor-outputs-xnat-110),
> currently on a feature branch. Do not assume an existing released image contains it.

## Prerequisites

- XNAT 1.10 or later with Container Service.
- Pipeline and reconciler builds containing assessor support.
- An XNAT **site administrator** account for registration. Container Service
  manager permissions alone are insufficient.

Pipeline runs use the launching user's project permissions, not the registration
account.

## Register and check

1. Follow [Deploying the reconciler](deploying-the-reconciler.md), using the
   compatible image and administrator credentials stored securely by the site.
2. Select the assessor-enabled pipeline and run reconciliation. `deploy-pipelines`
   registers its type and site-wide Custom Form before installing or updating the
   command. `install-command` also performs registration; image-label discovery
   alone does not.
3. Check reconciliation succeeded, then enable the command for the site and test
   project as required by the approval policy.
4. Run the pipeline with test data and verify its
   [files, scalar fields and provenance](../../users/how-to/finding-assessor-results.md).

## Maintain and troubleshoot

Existing compatible types and forms are reused. Output-field changes create a new
form revision; existing results are retained. Avoid editing generated forms:
registration detects modified or conflicting definitions instead of overwriting them.

| Symptom | Check |
| --- | --- |
| Registration fails | Administrator permissions, enabled datatype, schema conflicts and whether the generated form was modified or disabled. |
| “Assessor definitions are not deployed” | Reinstall through `deploy-pipelines` or `install-command`, not image-label discovery alone. |
| Upload fails or results are incomplete | Container Service logs, launching user's project permissions and required outputs. Upload finalization is not an atomic transaction. |
| Legacy output storage is used | XNAT version; servers older than 1.10 intentionally use the fallback. |

After correcting the cause, retry registration or the run. Do not delete existing
types, forms or results to resolve a conflict without first assessing the impact.
Escalate deployment problems to the site administrator and pipeline-specific
failures to pipeline maintainers, including the workflow ID and relevant logs.
