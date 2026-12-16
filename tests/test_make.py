import json
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner
from pydra2app.core.cli import make
from frametree.core.utils import show_cli_trace

from scripts import release_catalogue, zenodo

PKG_PATH = Path(__file__).parent.parent.absolute()

runner = CliRunner()


def test_make_fmriprep():
    results = runner.invoke(
        make,
        [
            f"{PKG_PATH}/specs/australian-imaging-service/human/neuro/mri/func/fmriprep.yaml",
            "xnat:XnatApp",
            "--raise-errors",
        ],
        catch_exceptions=False,
    )

    print(show_cli_trace(results))


@pytest.mark.parametrize(
    "publication",
    [
        {"kind": "ais-developed"},
        {
            "kind": "wrapper",
            "upstream": {"title": "External tool", "url": "https://example.org/tool"},
        },
    ],
)
def test_classified_spec_loads_for_release(tmp_path, publication):
    root = tmp_path / "specs"
    spec_dir = root / "example"
    spec_dir.mkdir(parents=True)
    source = (
        PKG_PATH / "specs/australian-imaging-service/human/neuro/mri/func/fmriprep.yaml"
    )
    spec = spec_dir / "pipeline.yaml"
    spec.write_text(
        source.read_text() + "\n" + yaml.safe_dump({"publication": publication})
    )
    app = release_catalogue.load_app(spec, root_dir=root)
    assert app.publication.kind == publication["kind"]
    serialized = tmp_path / "embedded-spec.yaml"
    app.save(serialized)
    embedded = release_catalogue.load_app(serialized, root_dir=root)
    assert embedded.publication.kind == publication["kind"]

    entry = {
        "id": "pipeline",
        "spec": "pipeline",
        "version": str(app.version),
        "image": "ghcr.io/example/pipeline@sha256:" + "a" * 64,
    }
    _, metadata, files = zenodo.build_metadata(
        entry, "example/pipelines", "b" * 40, spec_dir
    )
    assert json.loads(files["release-metadata.json"])["publication"] == publication
    if publication["kind"] == "wrapper":
        assert {
            "identifier": publication["upstream"]["url"],
            "relation": "isDerivedFrom",
        } in metadata["related_identifiers"]
