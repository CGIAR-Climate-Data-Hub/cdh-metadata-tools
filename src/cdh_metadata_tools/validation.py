"""Validate an authoring document against the CDH JSON Schema.

The canonical schemas live in the ``cdh-metadata-standard`` repo and are
published at versioned URLs
(``https://cgiar-climate-data-hub.github.io/cdh-metadata-standard/v0.2.0/...``).
For offline/CI use, point ``schema_path`` at a local copy (e.g. a vendored
``spec/schemas/`` tree). ``referencing`` resolves the ``$ref`` graph between
the core schema, profile and extensions.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

# Schema version this tool targets. Bump in lockstep with the standard.
CDH_SCHEMA_VERSION = "v0.2.0"


def validate_record(
    mcf: dict[str, Any], schema_path: str | Path | None = None
) -> list[str]:
    """Return a list of human-readable validation errors (empty == valid).

    If ``schema_path`` is ``None`` no JSON Schema check is performed and an
    empty list is returned; callers should still rely on model parsing for
    basic structural guarantees.
    """
    if schema_path is None:
        return []

    import jsonschema

    schema = json.loads(Path(schema_path).read_text(encoding="utf-8"))
    validator_cls = jsonschema.validators.validator_for(schema)
    validator_cls.check_schema(schema)
    validator = validator_cls(schema)

    errors = []
    for err in sorted(validator.iter_errors(mcf), key=lambda e: list(e.path)):
        location = "/".join(str(p) for p in err.path) or "<root>"
        errors.append(f"{location}: {err.message}")
    return errors
