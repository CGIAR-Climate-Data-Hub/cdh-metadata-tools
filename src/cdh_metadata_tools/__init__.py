"""CDH Metadata Tools.

Convert records written in the CDH Metadata Authoring format (YAML) into
community catalog formats (STAC, OGC API - Records, ...).

Design mirrors pygeometa: a lenient authoring document is parsed into a typed
internal model, then handed to a pluggable *output schema* that knows how to
serialize it to one target format.
"""

from __future__ import annotations

__version__ = "0.1.0"


def main() -> None:
    """Console-script entry point (``metadata-tools``)."""
    from cdh_metadata_tools.cli import run

    raise SystemExit(run())
