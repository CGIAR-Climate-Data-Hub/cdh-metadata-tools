"""Sanity report for a CDH record (powers ``metadata-tools info``).

Mirrors pygeometa's ``metadata info``: a quick, human-readable summary of what
a record contains and what the STAC format will produce from it. The record
has already passed the schema, so this only describes. A data entry that
cannot become Items is logged as a warning by the STAC format itself.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from cdh_metadata_tools.formats.stac import to_collection
from cdh_metadata_tools.formats.stac.common import get
from cdh_metadata_tools.formats.stac.items import to_items


def build_report(record: dict[str, Any], folder: Path) -> dict[str, Any]:
    """Summarise a checked record. `folder` is where the record file lives."""
    collection = to_collection(record)
    # readable extension short-names from the URIs the STAC format declares
    ext_names = [
        uri.split("stac-extensions.github.io/")[-1].split("/")[0]
        if "stac-extensions.github.io" in uri
        else uri
        for uri in collection.stac_extensions
    ]
    structures = record.get("structures", [])

    return {
        "identity": {
            "id": record["id"],
            "title": record.get("title"),
            "resource_type": record.get("resource_type") or "(unset)",
            "license": record["license"],
            "version": record.get("version"),
        },
        "coverage": {
            "bbox": get(record, "spatial.bbox"),
            "crs": get(record, "spatial.crs"),
            "temporal": _temporal_summary(record),
        },
        "content": {
            "structures": [s["name"] for s in structures],
            "dimensions": _names(structures, "dimensions"),
            "variables": _names(structures, "variables"),
            "data_entries": len(record.get("data", [])),
            "processing_steps": [s.get("id") for s in record.get("processing", [])],
        },
        "outputs": {
            "stac_extensions": ext_names,
            "stac_assets": len(collection.assets),
            "stac_items": len(to_items(record, folder)),
        },
    }


def _names(structures: list[dict[str, Any]], key: str) -> list[str]:
    """Each dimension or variable name once, in the order the record lists them."""
    names = [field["name"] for s in structures for field in s.get(key, [])]
    return list(dict.fromkeys(names))


def _temporal_summary(record: dict[str, Any]) -> str | None:
    t = record.get("temporal")
    if not t:
        return None
    if t.get("date"):
        return str(t["date"])
    if t.get("start_date") or t.get("end_date"):
        return f"{t.get('start_date') or '..'} / {t.get('end_date') or '..'}"
    return None


def format_report(report: dict[str, Any]) -> str:
    ident = report["identity"]
    cov = report["coverage"]
    content = report["content"]
    out = report["outputs"]

    lines = [
        f"id            {ident['id']}",
        f"title         {ident['title']}",
        f"resource_type {ident['resource_type']}",
        f"license       {ident['license']}",
        "",
        f"bbox          {cov['bbox']}",
        f"crs           {cov['crs'] or '(none)'}",
        f"temporal      {cov['temporal'] or '(none)'}",
        "",
        f"structures    {', '.join(content['structures']) or '(none)'}",
        f"dimensions    {', '.join(content['dimensions']) or '(none)'}",
        f"variables     {', '.join(content['variables']) or '(none)'}",
        f"processing    {', '.join(n for n in content['processing_steps'] if n) or '(none)'}",
        "",
        f"STAC assets   {out['stac_assets']}",
        f"STAC items    {out['stac_items']}",
        f"STAC exts     {', '.join(out['stac_extensions']) or '(none)'}",
    ]
    return "\n".join(lines)
