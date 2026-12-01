---
title: "Publishing a new pipeline to the reconciler"
weight: 30
owner: "James"
---

Publish a pipeline through the release workflow. Do not install commands separately
on every node.

## Prepare the pipeline

1. Add or update its YAML spec under `specs/australian-imaging-service/`, following
   the [naming convention](../reference/pipeline-naming.md). Keep the path stable:
   it determines the pipeline ID used by site filters.
2. Increment the version when changing a published spec. Build planning rejects
   changed specs with an unchanged version and version decreases.
3. Describe inputs, outputs, parameters, resources and required licences. Include
   the [publication metadata](publishing-zenodo-references.md).
4. Open a pull request and check the build and generated XNAT command artifacts.
   Test the pipeline on representative data. If it is listed in the workflow's
   `EXCLUDED` block, remove that entry only when it is ready for release.

Document breaking changes in release notes and tell node operators about changes
that need reconfiguration. Renaming a spec creates a new pipeline ID; the
reconciler does not remove its old commands.

## Release and verify

A release maintainer creates a tag at the approved commit. Only tag pushes publish
pipeline images and a release catalogue.

Check the release workflow and its assets:

- `pipeline-release.json` contains the pipeline ID and version.
- Its image is pinned by digest and its XNAT command assets have checksums.
- The expected command assets are attached to the release.

Node reconcilers pick up the catalogue on their next scheduled run. Installation
depends on each site's filters and approval policy; publication does not guarantee
that every site enables the pipeline immediately.

## If publication or installation fails

Check the failed Actions step for build, metadata or catalogue errors. Correct
the cause and follow the [release retry rules](../explanation/release-process.md#publication-and-retries);
do not move published tags or overwrite images. For node-side failures, ask the
site operator for the reconciler's pipeline status and error.

See the [catalogue reference](../reference/release-catalogue.md) and
[node deployment guide](../../ict/how-to/deploying-the-reconciler.md).
