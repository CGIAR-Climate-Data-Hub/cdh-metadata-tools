"""Sanity report for a CDH record (powers ``metadata-tools info``).

Mirrors pygeometa's ``metadata info``: a quick, human-readable summary of what
a record contains and what the encoders will produce from it, plus soft
completeness warnings. This is NOT schema validation (see ``validation.py`` and
the pystac path for that) - it never fetches anything and never fails a record;
it just describes and flags.
"""

from __future__ import annotations

from typing import Any

import pystac

from cdh_metadata_tools.errors import RecordError
from cdh_metadata_tools.model import CDHRecord
from cdh_metadata_tools.schemas import SCHEMAS
from cdh_metadata_tools.schemas.stac import (
    build_collection,
    build_item,
    is_raster,
    template_tokens,
)


def _stac_object(record: CDHRecord) -> pystac.Collection | pystac.Item | None:
    """What this record encodes to, or None when it cannot encode at all.

    Describing an incomplete record is the point of this command, so a refusal
    is reported as an empty output rather than raised.
    """
    try:
        return build_collection(record) if record.is_geospatial else build_item(record)
    except RecordError:
        return None


def build_report(record: CDHRecord) -> dict[str, Any]:
    stac = _stac_object(record)
    # readable extension short-names from the URIs the STAC encoder declares
    ext_names = [
        uri.split("stac-extensions.github.io/")[-1].split("/")[0]
        if "stac-extensions.github.io" in uri
        else uri
        for uri in (stac.stac_extensions if stac else [])
    ]

    return {
        "identity": {
            "id": record.id,
            "title": record.title,
            "resource_type": record.resource_type or "(unset)",
            "license": record.license or "(unset)",
            "version": record.version or None,
        },
        "coverage": {
            "geospatial": record.is_geospatial,
            "bbox": (record.spatial.bbox if record.spatial else None),
            "crs": (record.spatial.crs if record.spatial else None),
            "temporal": _temporal_summary(record),
        },
        "content": {
            "dimensions": [d.get("name") for d in record.dimensions],
            "variables": [v.get("name") for v in record.variables],
            "classified_variables": [c.get("variable") for c in record.classes],
            "data_entries": len(record.data),
            "processing_steps": [s.get("id") for s in record.processing],
        },
        "outputs": {
            "schemas": sorted(SCHEMAS),
            "primary": "stac" if record.is_geospatial else "ogc-records",
            "stac_extensions": ext_names,
            "stac_assets": len(stac.assets) if stac else 0,
            # a non-spatial record is itself the one Item
            "stac_items": len(list(stac.get_items()))
            if isinstance(stac, pystac.Collection)
            else int(stac is not None),
        },
        "warnings": _warnings(record),
    }


def _temporal_summary(record: CDHRecord) -> str | None:
    t = record.temporal
    if not t:
        return None
    if t.date:
        return str(t.date)
    if t.start_date or t.end_date:
        return f"{t.start_date or '..'} / {t.end_date or '..'}"
    return None


def _warnings(record: CDHRecord) -> list[str]:
    warns: list[str] = []
    if not record.id:
        warns.append("missing required field: id")
    if not record.title:
        warns.append("missing required field: title")
    if not record.license:
        warns.append("missing required field: license")
    if not record.resource_type:
        warns.append("missing resource_type")
    has_licensor = any("licensor" in (c.roles or []) for c in record.contact)
    if not has_licensor:
        warns.append("no contact with a 'licensor' role (standard requires one)")
    if not record.citation and not record.doi:
        warns.append("no citation and no doi (one is required)")
    if not any(d.locations for d in record.data):
        warns.append("no data[].locations (at least one access URL is required)")
    if record.is_geospatial and not (record.spatial and record.spatial.crs):
        warns.append("geospatial record without spatial.crs (projection code missing)")
    warns.extend(_routing_warnings(record))
    return warns


def _routing_warnings(record: CDHRecord) -> list[str]:
    """Where a record is legal but will land somewhere its author did not mean.

    Output placement is decided by media type, so an unstated one is silent.
    The rest are shapes the encoder cannot verify - it never opens a file, so
    only a human can say whether two templated rasters share a grid.
    """
    warns = []
    for i, d in enumerate(record.data):
        if d.locations and not d.media_type:
            warns.append(
                f"data[{i}] {d.name or ''!r} has no media_type, so it becomes a "
                "Collection asset - which STAC search and a stac-geoparquet "
                "mirror never read. Set it to route a raster to an Item."
            )

    templated = [
        d for d in record.data if d.locations and is_raster(d) and d.href_template
    ]
    if len(templated) > 1:
        names = ", ".join(repr(d.name) for d in templated)
        warns.append(
            f"{len(templated)} templated raster entries ({names}) share one Item. "
            "If they are variables of one grid, declare them in variables[] and "
            "template on {variable} instead: the axis then reaches "
            "cgiar-cdh:partition and each asset describes only its own band. "
            "If they are separate datasets, they belong in separate records."
        )
        axes = [set(template_tokens(d.href_template or "")) for d in templated]
        if not set.intersection(*axes):
            spelled = "; ".join(
                f"{d.name}: {sorted(a) or '(none)'}"
                for d, a in zip(templated, axes, strict=True)
            )
            warns.append(
                f"those entries expand over disjoint axes ({spelled}), so they are "
                "probably two datasets in one record"
            )
    return warns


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
        f"geospatial    {cov['geospatial']}"
        + (f"  bbox={cov['bbox']}" if cov["bbox"] else ""),
        f"crs           {cov['crs'] or '(none)'}",
        f"temporal      {cov['temporal'] or '(none)'}",
        "",
        f"dimensions    {', '.join(n for n in content['dimensions'] if n) or '(none)'}",
        f"variables     {', '.join(n for n in content['variables'] if n) or '(none)'}",
        f"classified    {', '.join(n for n in content['classified_variables'] if n) or '(none)'}",
        f"processing    {', '.join(n for n in content['processing_steps'] if n) or '(none)'}",
        "",
        f"primary       {out['primary']}",
        f"schemas       {', '.join(out['schemas'])}",
        f"STAC assets   {out['stac_assets']}",
        f"STAC items    {out['stac_items']}",
        f"STAC exts     {', '.join(out['stac_extensions']) or '(none)'}",
    ]
    if report["warnings"]:
        lines.append("")
        lines.append(f"warnings ({len(report['warnings'])}):")
        lines.extend(f"  - {w}" for w in report["warnings"])
    return "\n".join(lines)
