"""Reading the CDH authoring document."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from cdh_metadata_tools.errors import RecordError


def read_mcf(path: str | Path) -> dict[str, Any]:
    """Read a CDH authoring YAML file into a plain dict.

    ``mcf`` ("metadata control file") is the pygeometa term we borrow for the
    raw authoring document, before it is parsed into the typed model.
    """
    text = Path(path).read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    if not isinstance(data, dict):
        raise RecordError(f"{path}: expected a YAML mapping at the top level")
    return data
