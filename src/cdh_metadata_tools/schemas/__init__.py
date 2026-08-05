"""Output-schema registry.

Add a new target format by implementing a ``BaseOutputSchema`` subclass and
registering it here (mirrors ``pygeometa/schemas/__init__.py``'s SCHEMAS dict).
"""

from __future__ import annotations

from cdh_metadata_tools.schemas.base import BaseOutputSchema
from cdh_metadata_tools.schemas.records import OGCRecordsOutputSchema
from cdh_metadata_tools.schemas.stac import STACOutputSchema

SCHEMAS: dict[str, type[BaseOutputSchema]] = {
    STACOutputSchema.name: STACOutputSchema,
    OGCRecordsOutputSchema.name: OGCRecordsOutputSchema,
    # TODO: DataPackage (frictionless) — pending scope confirmation with the team
    # "datapackage": DataPackageOutputSchema,
}


def get_schema(name: str) -> BaseOutputSchema:
    try:
        return SCHEMAS[name]()
    except KeyError:
        raise KeyError(
            f"unknown schema {name!r}; available: {', '.join(sorted(SCHEMAS))}"
        ) from None


__all__ = ["SCHEMAS", "get_schema", "BaseOutputSchema"]
