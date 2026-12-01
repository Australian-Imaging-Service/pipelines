---
title: "Citing a pipeline"
weight: 30
draft: true
owner: "James"
---

Use a version-specific Zenodo reference to identify the pipeline used in your
analysis.

> Production references are the intended workflow. Current automated records are
> in Zenodo Sandbox and have test DOIs, not production citations.

## Find the correct version

1. Identify the pipeline and version from your run details or
   [result provenance](finding-assessor-results.md). Ask the site operator if these
   are unavailable.
2. Find the corresponding record on [Zenodo](https://zenodo.org/) by pipeline title,
   then select the version used.
3. Check its creators, version and source link. Compare the image digest with your
   run provenance when available; do not substitute the latest version.

## Cite the record

Use Zenodo's citation export for that version and your publication's required
format. Prefer the version DOI over the concept DOI, which represents the work
across versions.

Also cite upstream software required by the pipeline's documentation. A reference
for an XNAT wrapper does not replace the underlying software's citation.

The record includes authors, licence, description, the pipeline spec and release
metadata linking to its source and image. If no matching production record exists,
ask pipeline maintainers for citation guidance rather than using a Sandbox DOI.
