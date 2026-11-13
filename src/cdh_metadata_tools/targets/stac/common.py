"""Plain helpers that read a record, shared by the Collection, Item and asset mappings."""

import calendar
import re
from datetime import UTC, datetime

from cdh_metadata_tools.targets import get
from cdh_metadata_tools.validation import SPEC_URL

from .template import TOKEN, structures_of

# The kinds of data entry that are published as Items. See `kind`
ITEM_KINDS = {"template", "inventory", "footprint"}


def kind(record: dict, entry: dict) -> str:
    """How a data entry is published (mapping-stac.md 5.1, 5.2, 5.4).

    - "template": an `href_template` lists its files. Published as Items.
    - "inventory": a `cdh-inventory` CSV lists its files. Published as Items.
    - "footprint": one file with its own `spatial`. Published as one Item.
    - "files": an `href_template` lists its files, but nothing dates them. An Item must
      have a time and none is invented, so each file is a Collection asset.
    - "index": only index files, such as a VRT, open it. They are Collection assets.
    - "asset": one file or store. A Collection asset.
    """
    dated = all(interval(record))
    if "href_template" in entry:
        tokens = {name for name, _ in TOKEN.findall(entry["href_template"])}
        # Files split on a time axis date themselves
        return "template" if dated or tokens & time_axes(record, entry) else "files"
    if "file_index" in entry:
        formats = [index["format"] for index in entry["file_index"]]
        # NOTE: an inventory is taken to date its files. Checking needs the record's folder
        return "inventory" if "cdh-inventory" in formats else "index"
    return "footprint" if "spatial" in entry and dated else "asset"


def time_axes(record: dict, entry: dict) -> set[str]:
    """The names of the temporal dimensions in the structures a data entry holds."""
    return {
        dimension["name"]
        for structure in structures_of(record, entry)
        for dimension in structure.get("dimensions", [])
        if dimension["type"] == "temporal"
    }


def cdh_extension(record: dict) -> str:
    """URL of the cgiar-cdh STAC extension, pinned to the release the record names."""
    return f"{SPEC_URL}/{record['cdh_schema_version']}/encodings/stac/schema.json"


def proj_code(record: dict) -> str | None:
    """`spatial.crs` when it is an authority code, such as EPSG:4326."""
    crs = get(record, "spatial.crs") or ""
    # NOTE: an OGC CRS URI, PROJ or WKT string is skipped; add when a record uses one
    return crs if re.fullmatch(r"[A-Za-z]+:\w+", crs) else None


def period(value) -> tuple[datetime, datetime]:
    """First and last second of a year, month, day, or instant."""
    value = str(value)
    if len(value) > 10:
        instant = datetime.fromisoformat(value)
        return instant, instant
    y, m, d = ([int(part) for part in value.split("-")] + [0, 0])[:3]
    last_day = d or calendar.monthrange(y, m or 12)[1]
    return (
        datetime(y, m or 1, d or 1, tzinfo=UTC),
        datetime(y, m or 12, last_day, 23, 59, 59, tzinfo=UTC),
    )


def interval(record: dict) -> list[datetime | None]:
    """The record's temporal coverage as [start, end]. None is unknown or open."""
    temporal = record.get("temporal") or {}
    start = temporal.get("date") or temporal.get("start_date")
    end = temporal.get("date") or temporal.get("end_date")
    return [period(start)[0] if start else None, period(end)[1] if end else None]


def bboxes(bbox) -> list[list[float]]:
    """One box or several as a list of boxes. STAC wants the union first when there are several."""
    if not bbox:
        raise ValueError("no spatial.bbox")
    boxes = bbox if isinstance(bbox[0], list) else [bbox]
    if len(boxes) > 1:
        # NOTE: 2D boxes only, and ignores antimeridian-crossing boxes
        west, south, east, north = zip(*boxes, strict=True)
        boxes = [[min(west), min(south), max(east), max(north)], *boxes]
    return boxes


def footprint(record: dict, entry: dict) -> list[float]:
    """The bbox of a data entry: its own when it has one, else the record's."""
    return bboxes(get(entry, "spatial.bbox") or get(record, "spatial.bbox"))[0]
