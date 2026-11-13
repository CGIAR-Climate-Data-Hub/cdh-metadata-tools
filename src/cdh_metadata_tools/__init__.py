"""CDH Metadata Tools.

Convert records written in the CDH Metadata Authoring format (YAML) into
community catalog formats (STAC, ...).

Design mirrors pygeometa: an authoring document is read, checked against the
CDH JSON Schema, then handed to a pluggable *target* that knows how to
serialize it to one community format.
"""

from importlib.metadata import version

# Read from the installed package, so pyproject.toml is the one place it is written
__version__ = version("cdh-metadata-tools")


def main() -> None:
    """Console-script entry point (``metadata-tools``)."""
    from cdh_metadata_tools.cli import run

    raise SystemExit(run())
