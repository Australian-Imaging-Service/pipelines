#!/usr/bin/env python
"""Generate Markdown docs for pipeline specs, loading them as XNAT apps.

A drop-in replacement for ``pydra2app make-docs`` (same arguments and options).
``make-docs`` always loads specs with the generic ``pydra2app.core`` ``App``
class, which rejects XNAT-only command fields such as ``assessor_outputs``
(needed by dataset- and subject-level commands). Every spec in this repo is
built as an XNAT image (``pydra2app make xnat``), so the docs are generated
from the same ``XnatApp`` class the image build uses.

Only depends on click and pydra2app(-xnat), so it can also be run inside a built
pipeline image, e.g. ``python /make_docs.py /pydra2app-spec.yaml /out ...``.
"""

from __future__ import annotations

import logging
import typing as ty
from importlib import import_module
from pathlib import Path

import click
from frametree.core.serialize import ClassResolver
from pydra2app.core.utils import DOCKER_HUB
from pydra2app.xnat import XnatApp


@click.command(
    help="""Build docs for one or more YAML pipeline specs.

SPEC_PATH is the path of a YAML spec file or a directory containing such files.

The generated documentation is saved to OUTPUT.
"""
)
@click.argument("spec_path", type=click.Path(exists=True, path_type=Path))
@click.argument("output", type=click.Path(path_type=Path))
@click.option(
    "--registry",
    default=DOCKER_HUB,
    help="The Docker registry the pipeline images are deployed to",
)
@click.option("--flatten/--no-flatten", default=False)
@click.option("--loglevel", default="warning", help="The level to display logs at")
@click.option(
    "--default-axes",
    default=None,
    help=(
        "The default axes to assume if a command doesn't state them, either the "
        "full path to the class (e.g. mypackage.axes:MyAxes) or the name of a "
        "module within the frametree.axes subpackage (e.g. 'medimage')"
    ),
)
@click.option(
    "--spec-root",
    type=click.Path(path_type=Path),
    default=None,
    help="The root path the specs are considered relative to, defaults to CWD",
)
def make_docs(
    spec_path: Path,
    output: Path,
    registry: str,
    flatten: bool,
    loglevel: str,
    default_axes: ty.Optional[str],
    spec_root: ty.Optional[Path],
) -> None:
    logging.basicConfig(level=getattr(logging, loglevel.upper()))

    output.mkdir(parents=True, exist_ok=True)

    axes = None
    if default_axes:
        if ":" in default_axes:
            axes = ClassResolver.fromstr(default_axes)
        else:
            try:
                mod = import_module(f"frametree.axes.{default_axes}")
            except ModuleNotFoundError as e:
                raise ValueError(
                    f"Could not find frametree.axes.{default_axes} module, does the "
                    f"'frametree-axes-{default_axes}' package need to be installed?"
                ) from e
            axes = getattr(mod, "Axes")

    image_specs = XnatApp.load_tree(
        spec_path,
        registry=registry,
        root_dir=spec_root,
        allow_deferred=True,
        default_axes=axes,
    )

    for image_spec in image_specs:
        image_spec.autodoc(output, flatten=flatten)
        logging.info("Successfully created docs for %s", image_spec.path)


if __name__ == "__main__":
    make_docs()
