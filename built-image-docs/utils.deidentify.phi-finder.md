---
source_file: /pydra2app-spec.yaml
title: utils.deidentify.phi-finder
weight: 10

---

## Package Info
|Key|Value|
|---|-----|
|Name|utils.deidentify.phi-finder|
|Title|PHI-Finder|
|Version|0.1.20-post2|
|Base image|`debian:bookworm-slim`|
|Maintainer|Pedro Faustini (pedro.faustini@mq.edu.au)|
|Info URL|https://github.com/Australian-Imaging-Service/phi-finder|

PHI-Finder is a tool for de-identifying DICOM files. It uses Tesseract OCR to extract text from images and then applies a set of rules to identify and remove sensitive information. The tool is designed to be easy to use and can be run from the command line or as part of a larger pipeline.

## Commands
|Key|Value|
|---|-----|
|Task|deidentify_dicom_files|
|Operates on|session|
#### Inputs
|Name|Data-type(s)|Required|Description|
|----|------------|--------|-----------|

#### Outputs
|Name|Data-type(s)|Always generated|Description|
|----|------------|----------------|-----------|

#### Parameters
|Name|Data-type(s)|Default|Description|
|----|------------|-------|-----------|
|`score_threshold`|<span data-toggle="tooltip" data-placement="bottom" title="field/decimal" aria-label="field/decimal">field/decimal</span>|`0.5`||
|`spacy_model_name`|<span data-toggle="tooltip" data-placement="bottom" title="field/text" aria-label="field/text">field/text</span>|`en_core_web_lg`||
|`destroy_pixels`|<span data-toggle="tooltip" data-placement="bottom" title="field/boolean" aria-label="field/boolean">field/boolean</span>|`True`||
|`use_transformers`|<span data-toggle="tooltip" data-placement="bottom" title="field/boolean" aria-label="field/boolean">field/boolean</span>|||
|`dry_run`|<span data-toggle="tooltip" data-placement="bottom" title="field/boolean" aria-label="field/boolean">field/boolean</span>|||
|`use_case`|<span data-toggle="tooltip" data-placement="bottom" title="field/text" aria-label="field/text">field/text</span>|`dicom_retain_patient_scan_private`||

|Key|Value|
|---|-----|
|Task|aggregate_reports|
|Operates on|dataset|
#### Inputs
|Name|Data-type(s)|Required|Description|
|----|------------|--------|-----------|

#### Outputs
|Name|Data-type(s)|Always generated|Description|
|----|------------|----------------|-----------|

#### Parameters
|Name|Data-type(s)|Default|Description|
|----|------------|-------|-----------|
|`report_entry_name`|<span data-toggle="tooltip" data-placement="bottom" title="field/text" aria-label="field/text">field/text</span>|`deidentification_report@deidentified`|Resource path of the per-session report entry to collect. Defaults to the path written by ``save_html_report``.|
|`output_entry_name`|<span data-toggle="tooltip" data-placement="bottom" title="field/text" aria-label="field/text">field/text</span>|`aggregated_deidentification_report@deidentified`|Resource path to write the aggregated report to on the constant row.|

