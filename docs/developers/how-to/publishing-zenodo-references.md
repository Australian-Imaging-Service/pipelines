---
title: "Publishing Zenodo references"
weight: 20
owner: "James"
draft: true
---

This guide describes the intended production workflow. The current implementation
publishes to **Zenodo Sandbox only**; production publication and authorship
classification are pending. Sandbox DOIs must not be used as production citations.

## Prepare the spec

Every selected pipeline needs `title`, `version`, `authors`, `docs.description`
and an explicit top-level `license` accepted by Zenodo. Confirm these with the
contributors. The licence covers the deposited material, not necessarily the
software inside the image; `required_licenses` describes runtime licence files.

For generated MONAI specs, set each model's `license` in
`scripts/monai_whitelist.yaml` so regeneration preserves it. Increment the pipeline
version when changing a published spec.

The planned `publication` metadata distinguishes an AIS-developed pipeline from
an XNAT wrapper. For wrappers, identify and credit the upstream software rather
than claiming authorship of it. Do not add this block until the supporting
pydra2app release and pipelines integration are available. See
[pydra2app's spec documentation](https://github.com/ArcanaFramework/pydra2app/blob/main/docs/source/building.rst)
for field syntax.

## Publish a version

1. Merge the reviewed spec and follow
   [Publishing to the reconciler](publishing-to-the-reconciler.md).
2. Check the release workflow's metadata validation and draft preparation.
3. After publication, open the logged DOI link and verify the title, version,
   creators, licence, description and attached files.

Each record contains `pipeline-spec.yaml` and `release-metadata.json`, linking to
the source commit and digest-pinned image. It does not archive the full source
tree or container image.

Successive versions belong to one Zenodo concept record. Use a version-specific
DOI to identify a particular release. Unchanged pipeline versions are skipped;
missing historical references are not automatically backfilled.

## Release account and recovery

Release maintainers manage the publishing account and its credentials. Keep tokens
in repository secrets, restrict access and update the secret when rotating a token.
For the current Sandbox workflow, use `ZENODO_SANDBOX_TOKEN` with `deposit:write`
and `deposit:actions` permissions. A production token is not interchangeable with it.

GitHub publication happens before Zenodo publication. A Zenodo failure can therefore
leave a published GitHub release without all its references. Inspect the failed
step and any conflicting draft, correct the cause and rerun the workflow.
Matching records are reused; mismatched records fail rather than being overwritten.
Do not delete or recreate records merely to bypass a version, licence or checksum
conflict.
