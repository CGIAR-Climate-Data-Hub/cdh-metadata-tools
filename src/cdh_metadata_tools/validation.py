"""Validate an authoring document against the CDH JSON Schema.

The canonical schemas live in the ``cdh-metadata-standard`` repo and are
published at versioned URLs. The bundled profile is self-contained, so one
download per release of the standard is all a check needs.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import Any
from urllib.request import urlopen

import jsonschema
from jsonschema.exceptions import best_match, relevance

SPEC_URL = "https://cgiar-climate-data-hub.github.io/cdh-metadata-standard"

# Seconds to wait on a download. Without a limit a server that stops answering stalls a build
TIMEOUT = 30


class FetchError(Exception):
    """A download a record depends on failed.

    This stops a build. The cause may be the network, so carrying on would
    publish a catalog with parts missing for no fault of the record.
    """


@cache
def load_schema(version: str, schema_path: str | Path | None = None) -> dict[str, Any]:
    """The bundled CDH profile for one release, published or from a local copy."""
    if schema_path is not None:
        return json.loads(Path(schema_path).read_text(encoding="utf-8"))
    url = f"{SPEC_URL}/{version}/schemas/profiles/cdh.schema.bundled.json"
    try:
        with urlopen(url, timeout=TIMEOUT) as response:
            return json.load(response)
    except OSError as error:
        raise FetchError(f"cannot fetch the schema for {version}: {error}") from None


def validate_record(
    record: dict[str, Any], schema_path: str | Path | None = None
) -> list[str]:
    """Return a list of human-readable validation errors (empty == valid).

    The record is checked against the release it names in
    ``cdh_schema_version``. The schema is the only record model, so the target
    modules rely on this check. Errors come most relevant first.
    """
    # NOTE: schema only. The standard's cross-field checks run in its CI
    schema = load_schema(record["cdh_schema_version"], schema_path)
    validator = jsonschema.validators.validator_for(schema)(schema)
    # "Unevaluated properties" lists every field once any other check fails, so it goes last
    errors = sorted(
        validator.iter_errors(record),
        key=lambda e: (e.validator != "unevaluatedProperties", relevance(e)),
        reverse=True,
    )
    # best_match picks the failing branch of an anyOf. The message is cut
    # because jsonschema can print the whole record in it
    causes = [best_match([error]) for error in errors]
    lines = [f"{cause.json_path}: {cause.message[:300]}" for cause in causes]
    return list(dict.fromkeys(lines))  # an allOf can report one fault many times
