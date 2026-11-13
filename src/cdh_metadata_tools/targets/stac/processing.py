"""`processing[]` as Processing extension fields and provenance links (mapping-stac.md 7)."""

import pystac
from pystac.extensions.base import ExtensionManagementMixin
from pystac.utils import datetime_to_str

from .common import period


class Processing(ExtensionManagementMixin[pystac.Collection]):
    """Declares the Processing extension, which pystac does not ship."""

    @classmethod
    def get_schema_uri(cls) -> str:
        return "https://stac-extensions.github.io/processing/v1.2.0/schema.json"


def add_provenance(collection: pystac.Collection, record: dict) -> None:
    """Add what holds for the whole record: the `source` step, and links to code and sources.

    The extension has no Collection-level fields of its own, so the `source` step goes on
    every provider that produced the data. A record cannot say which of several did the step.
    """
    steps = record.get("processing", [])
    for step in steps:
        code = step.get("code", {})
        if "url" in code:
            _link(collection, "processing-expression", code, "cgiar-cdh:code_version")
        for source in step.get("derived_from", []):
            # NOTE: a source named by `id` waits until ids resolve to URLs
            if "url" in source:
                _link(collection, "derived_from", source, "cgiar-cdh:source_version")

    producers = [
        provider
        for provider in collection.providers or []
        if pystac.ProviderRole.PRODUCER in (provider.roles or [])
    ]
    fields = _fields([step for step in steps if step["id"] == "source"])
    if producers and fields:
        for producer in producers:
            producer.extra_fields.update(fields)
        Processing.ensure_has_extension(collection, add_if_missing=True)


def add_steps(
    target: pystac.Asset | pystac.ItemAssetDefinition, record: dict, entry: dict
) -> None:
    """Add the steps after `source` that a data entry names in `processing_steps`."""
    named = entry.get("processing_steps", [])
    steps = [
        step
        for step in record.get("processing", [])
        if step["id"] in named and step["id"] != "source"
    ]
    if fields := _fields(steps):
        held = (
            target.extra_fields
            if isinstance(target, pystac.Asset)
            else target.properties
        )
        held.update(fields)
        Processing.ensure_owner_has_extension(target, add_if_missing=True)


def _link(
    collection: pystac.Collection, rel: str, target: dict, version_field: str
) -> None:
    extra = {version_field: target["version"]} if "version" in target else {}
    link = pystac.Link(
        rel, target["url"], title=target.get("title"), extra_fields=extra
    )
    collection.add_link(link)


def _fields(steps: list[dict]) -> dict:
    """Several steps read as one: their descriptions in order, the last date, all the code."""
    fields: dict = {}
    if lineage := "\n\n".join(s["description"] for s in steps if "description" in s):
        fields["processing:lineage"] = lineage
    if dates := [step["date"] for step in steps if "date" in step]:
        fields["processing:datetime"] = datetime_to_str(period(dates[-1])[0])
    software = {
        # Named after the last part of the code's URL, as the mapping says
        code["url"].rstrip("/").rsplit("/", 1)[-1]: code["version"]
        for step in steps
        if {"url", "version"} <= (code := step.get("code", {})).keys()
    }
    if software:
        fields["processing:software"] = software
    return fields
