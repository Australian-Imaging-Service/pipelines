---
title: "Using assessor outputs"
weight: 40
draft: true
owner: "James"
---

Use assessor outputs to store files, scalar results and provenance together in
XNAT.

> Requires the
> [pydra2app-xnat assessor implementation](https://github.com/ArcanaFramework/pydra2app-xnat/blob/issue72-dynamic-assessors/README.md#pipeline-assessor-outputs-xnat-110),
> currently on a feature branch, in both deployment tooling and pipeline images.

## Configure the command

Add these fields to the command in your existing spec:

```yaml
operates_on: medimage/session
assessor_outputs: true
```

Choose the frequency to match the analysis:

| `operates_on` | Run scope | Container Service REST `root` |
| --- | --- | --- |
| `medimage/session` | One session | `SESSION` |
| `medimage/subject` | One subject | `SUBJECT` |
| `medimage/dataset` | Whole project | `PROJECT` |

For REST launches, `root` is the wrapper's external-input name, not an XNAT datatype.
Session and subject execution requires exactly one row ID; dataset execution takes
no row IDs. Subject inputs are retrieved through the API.

Declare scalar outputs explicitly in `sinks`; supported types are string, integer,
float and boolean. File outputs become named resources, while scalar values become
Custom Form fields. `internal_upload` cannot be combined with assessor outputs.

## Build, install and test

1. Increment the published spec's version, rebuild the image and follow
   [Publishing to the reconciler](publishing-to-the-reconciler.md).
2. Ask a site administrator to
   [register the command's type and form](../../ict/how-to/dynamic-assessor-types.md).
3. Test on XNAT 1.10+: check files, scalar values, provenance and searching form
   fields. Test a failed run and a rerun, not only initial success.

Outputs are staged until task execution succeeds. Final uploads can still fail
partway through; inspect the run logs before treating results as complete.

Types remain stable for the same command identity and frequency. Output-field
changes create form revisions. Matching reruns reuse the assessor and reconcile
its file resources, including removing files no longer produced.

Commands without opt-in are unchanged; older XNAT versions use legacy storage.
Reading these results as FrameTree derivatives is separate work.
