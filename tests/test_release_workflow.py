"""Checks the catalogue producer's GitHub Actions handoff without publishing."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/release.yml"


@pytest.fixture
def jobs():
    return yaml.safe_load(WORKFLOW.read_text())["jobs"]


def step(job, name):
    return next(item for item in job["steps"] if item.get("name") == name)


def test_release_gating_permissions_and_queue(jobs):
    assert (
        jobs["build-and-deploy"]["if"]
        == "needs.discover-specs.outputs.has-builds == 'true'"
    )
    publisher = jobs["publish-catalogue"]
    assert publisher["needs"] == ["discover-specs", "build-and-deploy"]
    condition = publisher["if"]
    for required in (
        "always()",
        "!cancelled()",
        "github.event_name == 'push'",
        "startsWith(github.ref, 'refs/tags/')",
        "needs.discover-specs.result == 'success'",
        "needs.build-and-deploy.result == 'success' || needs.build-and-deploy.result == 'skipped'",
    ):
        assert required in condition
    assert step(publisher, "Download built entries")["if"] == (
        "needs.discover-specs.outputs.has-builds == 'true'"
    )
    for name in (
        "Push built Docker image",
        "Record immutable image and commands",
        "Upload immutable release entry",
    ):
        condition = step(jobs["build-and-deploy"], name)["if"]
        assert "github.event_name == 'push'" in condition
        assert "startsWith(github.ref, 'refs/tags/')" in condition
    names = [item.get("name") for item in publisher["steps"]]
    assert (
        names.index("Prepare Zenodo release drafts")
        < names.index("Publish complete GitHub Release")
        < names.index("Publish Zenodo references")
    )
    assert (
        "startsWith(github.ref, 'refs/tags/')"
        in step(jobs["build-and-deploy"], "Prepare Zenodo draft")["if"]
    )
    preflight = step(jobs["discover-specs"], "Validate Zenodo release metadata")
    assert "startsWith(github.ref, 'refs/tags/')" in preflight["if"]
    assert "--inventory release-inventory.json" in preflight["run"]
    assert publisher["permissions"]["contents"] == "write"
    assert jobs["build-and-deploy"]["permissions"]["contents"] == "read"
    assert (
        "git merge-base --is-ancestor"
        in step(publisher, "Retrieve previous published catalogue")["run"]
    )
    concurrency = yaml.safe_load(WORKFLOW.read_text())["concurrency"]
    assert concurrency["queue"] == "max"
    assert concurrency["cancel-in-progress"] is False


def test_inventory_is_shared_with_builds_and_publication(jobs):
    assert jobs["discover-specs"]["needs"] == "validate-catalogue"
    upload = step(jobs["discover-specs"], "Upload release plan")["with"]
    assert set(upload["path"].split()) == {
        "release-plan.json",
        "release-inventory.json",
    }
    for job, name in (
        ("build-and-deploy", "Download release inventory"),
        ("publish-catalogue", "Download release plan and inventory"),
    ):
        assert step(jobs[job], name)["with"]["name"] == upload["name"]
    assert (
        'spec_args+=(--spec "$spec")'
        in step(jobs["discover-specs"], "Plan pipeline builds")["run"]
    )
    assert (
        "pip install ."
        in step(jobs["discover-specs"], "Install release planning dependencies")["run"]
    )


def test_command_json_validation_runs_before_upload_and_push(jobs):
    build = jobs["build-and-deploy"]
    names = [item.get("name") for item in build["steps"]]
    assert (
        names.index("Dump XNAT command JSON to file")
        < names.index("Validate XNAT command JSON")
        < names.index("Upload XNAT command JSON artifacts")
        < names.index("Push built Docker image")
    )
    validation = step(build, "Validate XNAT command JSON")
    assert "if" not in validation
    assert validation["env"]["SPEC"] == "${{ matrix.spec }}"
    assert "validate-commands" in validation["run"]
    assert '--spec "$SPEC" --commands-dir xnat_commands' in validation["run"]


def test_zenodo_metadata_dry_run_precedes_registry_planning(jobs):
    discover = jobs["discover-specs"]
    names = [item.get("name") for item in discover["steps"]]
    dry_run = "Dry-run Zenodo metadata validation"
    assert (
        names.index("Discover selected specs")
        < names.index(dry_run)
        < names.index("Plan pipeline builds")
    )
    validation = step(discover, dry_run)
    assert "if" not in validation
    assert "env" not in validation
    assert "validate-specs" in validation["run"]
    assert "--selected-specs selected-specs.txt" in validation["run"]


def test_matrix_artifacts_feed_publication(jobs):
    assert step(jobs["build-and-deploy"], "Upload immutable release entry")["with"][
        "name"
    ].startswith("pipeline-entry-")
    assert step(jobs["publish-catalogue"], "Download built entries")["with"] == {
        "pattern": "pipeline-entry-*",
        "path": "built-entries",
    }


def test_reconciler_image_is_built_always_and_pushed_only_on_tags(jobs):
    job = jobs["reconciler-image"]
    assert "needs" not in job
    for name in ("Build reconciler image", "Check reconciler CLI"):
        assert "if" not in step(job, name)
    for name in ("Login to Docker registry", "Push reconciler image"):
        condition = step(job, name)["if"]
        assert "github.event_name == 'push'" in condition
        assert "startsWith(github.ref, 'refs/tags/')" in condition
    assert "already exists" in step(job, "Push reconciler image")["run"]


def test_run_steps_have_valid_bash_syntax(jobs):
    for job in jobs.values():
        for item in job["steps"]:
            if "run" in item:
                result = subprocess.run(
                    ["bash", "-n"],
                    input=item["run"],
                    text=True,
                    capture_output=True,
                    check=False,
                )
                assert result.returncode == 0, (
                    item.get("name"),
                    result.stderr,
                )


@pytest.mark.parametrize("builds", [[], ["utils/deidentify/phi-finder"]])
def test_planning_shell_hands_off_changed_and_unchanged_candidates(
    jobs, tmp_path, builds
):
    bash = shutil.which("bash")
    if Path("/opt/homebrew/bin/bash").exists():
        bash = "/opt/homebrew/bin/bash"
    assert bash
    major = subprocess.check_output([bash, "-c", "echo ${BASH_VERSINFO[0]}"], text=True)
    if int(major) < 4:
        pytest.skip("The workflow runs under Bash 4+ on Ubuntu")
    if not shutil.which("jq"):
        pytest.skip("The workflow's JSON handoff requires jq")
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    for name, body in {
        "pydra2app": 'printf "%s\\n" "$@" > cli-args.txt\nprintf "%s" "$TEST_PLAN"\n',
        "python": 'printf "%s\\n" "$@" > inventory-args.txt\n',
    }.items():
        executable = fake_bin / name
        executable.write_text("#!/bin/sh\nset -eu\n" + body)
        executable.chmod(0o755)
    selected = ["utils/deidentify/phi-finder", "human/abdomen/ct/spleen"]
    plan = {
        "build": builds,
        "unchanged": [spec for spec in selected if spec not in builds],
    }
    (tmp_path / "selected-specs.txt").write_text("\n".join(selected) + "\n")
    output = tmp_path / "github-output"
    env = {
        **os.environ,
        "PATH": str(fake_bin) + os.pathsep + os.environ["PATH"],
        "GITHUB_OUTPUT": str(output),
        "TEST_PLAN": json.dumps(plan),
    }
    subprocess.run(
        [
            bash,
            "-e",
            "-o",
            "pipefail",
            "-c",
            step(jobs["discover-specs"], "Plan pipeline builds")["run"],
        ],
        cwd=tmp_path,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    outputs = dict(line.split("=", 1) for line in output.read_text().splitlines())
    assert json.loads(outputs["specs"]) == builds
    assert outputs["has-builds"] == str(bool(builds)).lower()
    assert json.loads((tmp_path / "release-plan.json").read_text()) == plan
    assert (tmp_path / "cli-args.txt").read_text().splitlines()[-4:] == [
        "--spec",
        selected[0],
        "--spec",
        selected[1],
    ]
    assert (tmp_path / "inventory-args.txt").read_text().splitlines()[:3] == [
        "-m",
        "scripts.release_catalogue",
        "inventory",
    ]
