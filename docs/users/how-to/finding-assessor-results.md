---
title: "Finding assessor results"
weight: 40
draft: true
owner: "James"
---

These instructions apply to assessor-enabled pipelines on XNAT 1.10 or later.
The feature requires a deployment containing the
[assessor implementation](https://github.com/ArcanaFramework/pydra2app-xnat/blob/issue72-dynamic-assessors/README.md#pipeline-assessor-outputs-xnat-110)

## Locate the result

1. Check that the Container Service run completed successfully.
2. Open the session or subject processed by the pipeline and find its assessor
   result. Whole-project analyses create project assets instead.
3. Open the result's resources for file outputs and its Custom Form for scalar
   measurements and run details. Form fields are also available in Advanced Search.

XNAT's default layouts are unchanged. XNAT 1.10 has no standard detail page for
browsing project-asset files.

## Check what produced it

The form records the pipeline, version, container image, parameters, input URIs and
workflow ID. Download `PROVENANCE/provenance.json` from the result's resources for
full provenance. Use this information when reporting results or
[citing the pipeline](citing-a-pipeline.md).

A matching rerun can update the existing result rather than create a separate
record. Files no longer produced are removed from its output resources.

## If results are missing

Check the run status and your project access. Runs use the launching user's project
permissions, and failed uploads can leave incomplete results. Older XNAT versions
and pipelines without assessor support use their existing output locations.

Contact site support for access or deployment problems, or pipeline maintainers
for failed analyses. Include the project, session or subject, pipeline version,
workflow ID and error message; do not share credentials or sensitive input data.
