"""Reading the CDH authoring document."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from cdh_metadata_tools.validation import FetchError, validate_record


def read_mcf(path: str | Path) -> dict[str, Any]:
    """Read a CDH authoring YAML file into a plain dict.

    ``mcf`` ("metadata control file") is the pygeometa term we borrow for the
    raw authoring document, before it is checked against the schema.
    """
    text = Path(path).read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    if not isinstance(data, dict) or "cdh_schema_version" not in data:
        raise ValueError(f"{path}: not a CDH record, it has no cdh_schema_version")
    return data


def load(path: str | Path) -> dict[str, Any]:
    """Read a record and check it against the schema release it names.

    Raises ValueError naming the file, the field, and the problem, or
    FetchError if the schema cannot be downloaded.
    """
    record = read_mcf(path)
    try:
        errors = validate_record(record)
    except FetchError as error:
        raise FetchError(f"{path}: {error}") from None
    if errors:
        raise ValueError(f"{path}: {errors[0]}")
    return record
