"""CDH Metadata Tools.

Convert records written in the CDH Metadata Authoring format (YAML) into
community catalog formats (STAC, ...).

Design mirrors pygeometa: an authoring document is read, checked against the
CDH JSON Schema, then handed to a pluggable *output format* that knows how to
serialize it to one target format.
"""

from __future__ import annotations

__version__ = "0.1.0"


def main() -> None:
    """Console-script entry point (``metadata-tools``)."""
    from cdh_metadata_tools.cli import run

    raise SystemExit(run())
