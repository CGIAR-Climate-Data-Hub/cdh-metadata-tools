"""Validate an authoring document against the CDH JSON Schema.

The canonical schemas live in the ``cdh-metadata-standard`` repo and are
published at versioned URLs. The bundled profile is self-contained - every
``$ref`` between the core schema, profile and extensions is already inlined -
so validating needs the one document and no reference resolution.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from cdh_metadata_tools.errors import RecordError

# Schema version this tool targets. Bump in lockstep with the standard.
CDH_SCHEMA_VERSION = "v0.3.0"
CDH_SCHEMA_URL = (
    "https://cgiar-climate-data-hub.github.io/cdh-metadata-standard/"
    f"{CDH_SCHEMA_VERSION}/schemas/profiles/cdh.schema.bundled.json"
)


def load_schema(schema_path: str | Path | None = None) -> dict[str, Any]:
    """The bundled profile, published or local.

    Fetching by default is what makes ``validate`` a real check; a local copy
    is for offline and CI use.
    """
    if schema_path is not None:
        return json.loads(Path(schema_path).read_text(encoding="utf-8"))
    try:
        with urllib.request.urlopen(CDH_SCHEMA_URL, timeout=30) as response:
            return json.loads(response.read())
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        raise RecordError(
            f"cannot fetch {CDH_SCHEMA_URL}: {err}; pass --schema-file to "
            "validate against a local copy"
        ) from err


def validate_record(
    mcf: dict[str, Any], schema_path: str | Path | None = None
) -> list[str]:
    """Return a list of human-readable validation errors (empty == valid)."""
    import jsonschema

    schema = load_schema(schema_path)
    validator_cls = jsonschema.validators.validator_for(schema)
    validator_cls.check_schema(schema)
    validator = validator_cls(schema)

    errors = []
    for err in sorted(validator.iter_errors(mcf), key=lambda e: list(e.path)):
        location = "/".join(str(p) for p in err.path) or "<root>"
        errors.append(f"{location}: {err.message}")
    return errors
