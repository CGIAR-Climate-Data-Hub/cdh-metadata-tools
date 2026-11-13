"""Sanity report for a CDH record (powers ``metadata-tools info``).

Mirrors pygeometa's ``metadata info``: a quick, human-readable summary of what
a record contains and what each target will produce from it. The record has
already passed the schema, so this only describes. A target that cannot
publish the record is reported as such, with its reason.
"""

from pathlib import Path
from typing import Any

from cdh_metadata_tools.targets import TARGETS, summary


def build_report(record: dict[str, Any], folder: Path) -> dict[str, Any]:
    """Summarise a checked record. `folder` is where the record file lives."""
    structures = record.get("structures", [])
    spatial = record.get("spatial", {})

    return {
        "identity": {
            "id": record["id"],
            "title": record.get("title"),
            "resource_type": record.get("resource_type") or "(unset)",
            "license": record["license"],
            "version": record.get("version"),
        },
        "coverage": {
            "bbox": spatial.get("bbox"),
            "crs": spatial.get("crs"),
            "temporal": _temporal_summary(record),
        },
        "content": {
            "structures": [s["name"] for s in structures],
            "dimensions": _names(structures, "dimensions"),
            "variables": _names(structures, "variables"),
            "data_entries": len(record.get("data", [])),
            "processing_steps": [s.get("id") for s in record.get("processing", [])],
        },
        "outputs": {target: _output(record, folder, target) for target in TARGETS},
    }


def _output(record: dict[str, Any], folder: Path, target: str) -> dict[str, Any] | str:
    """What one target would publish, or why it cannot publish this record."""
    try:
        return summary(record, folder, target)
    except ValueError as error:
        return f"not published: {error}"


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

    lines = [
        f"id            {ident['id']}",
        f"title         {ident['title']}",
        f"resource_type {ident['resource_type']}",
        f"license       {ident['license']}",
        f"version       {ident['version'] or '(none)'}",
        "",
        f"bbox          {cov['bbox']}",
        f"crs           {cov['crs'] or '(none)'}",
        f"temporal      {cov['temporal'] or '(none)'}",
        "",
        f"structures    {', '.join(content['structures']) or '(none)'}",
        f"dimensions    {', '.join(content['dimensions']) or '(none)'}",
        f"variables     {', '.join(content['variables']) or '(none)'}",
        f"data entries  {content['data_entries']}",
        f"processing    {', '.join(n for n in content['processing_steps'] if n) or '(none)'}",
        "",
    ]
    for target, output in report["outputs"].items():
        if isinstance(output, str):
            lines.append(f"{target:13} {output}")
        else:
            lines += [
                f"{f'{target} {key}':13} {value}" for key, value in output.items()
            ]
    return "\n".join(lines)
