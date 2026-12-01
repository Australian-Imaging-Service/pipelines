---
title: "Dynamic assessor types"
weight: 10
draft: true
owner: "James"
---

Dynamic assessor types give pipeline results their own identifiable records in
XNAT. Files, scalar measurements and run provenance can be found together rather
than treated as unrelated uploads.

> This feature is implemented on a
> [pydra2app-xnat feature branch](https://github.com/ArcanaFramework/pydra2app-xnat/blob/issue72-dynamic-assessors/README.md#pipeline-assessor-outputs-xnat-110).
> Deployment requires a build containing that implementation.

## Result organization

The command's execution frequency determines where its results belong:

| Pipeline scope | Result location |
| --- | --- |
| Session | Assessor attached to the imaging session |
| Subject | Assessor attached to the subject |
| Dataset | Project asset |

File outputs are stored in named resources. Scalar outputs and run details appear
in a Custom Form, whose fields can be queried through Advanced Search. Full
provenance is stored in `PROVENANCE/provenance.json`.

The following mock-up illustrates the intended presentation, not a change to
XNAT's default layout:

![Assessor mock-up](assessor-mock-up.png)

## Types, forms and repeated runs

The type identifies the pipeline command and execution frequency. Changes to
result fields create a new form revision, preserving previous forms and values.
Existing types, forms and labels are not renamed.

Runs with matching pipeline, version, image, inputs, parameters and output
configuration reuse the result record. File resources are reconciled on rerun,
so a rerun is not a separate immutable history entry.

## Compatibility

Pipelines opt in individually. On XNAT 1.10 or later, installation registers the
type and form; no separate assessor service is needed. Older XNAT versions fall
back to existing output storage. Pipelines without opt-in are unchanged.

XNAT 1.10 does not provide a standard detail page for project-asset files.
See [Enabling dynamic assessor types](../../how-to/dynamic-assessor-types.md) for
setup and [Finding assessor results](../../../users/how-to/finding-assessor-results.md)
for user guidance.
