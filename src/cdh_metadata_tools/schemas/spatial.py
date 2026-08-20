"""Spatial extents, shared by both output formats.

Longitudes are circular, so a box may run east past 180 and wrap (west > east,
RFC 7946 §5.2). Plain min/max on such a box points the wrong way round the
globe, so both helpers below work on arcs rather than intervals.
"""

from __future__ import annotations

from typing import Any

from cdh_metadata_tools.model import CDHRecord


def _xy(bbox: list[float]) -> tuple[float, float, float, float]:
    """(west, south, east, north) from a 2D or 3D box."""
    if len(bbox) == 6:
        return bbox[0], bbox[1], bbox[3], bbox[4]
    return bbox[0], bbox[1], bbox[2], bbox[3]


def _wrap(lon: float) -> float:
    return (lon + 180) % 360 - 180


def crosses_antimeridian(bbox: list[float]) -> bool:
    west, _, east, _ = _xy(bbox)
    return west > east


def _lon_union(spans: list[tuple[float, float]]) -> tuple[float, float]:
    """The narrowest eastward arc covering every span.

    Trying each span's west as the origin is enough: the covering arc must
    start at one of them.
    """
    widths = [e - w if e >= w else e - w + 360 for w, e in spans]
    cover, start = min(
        (
            max(
                (w - origin) % 360 + width
                for (w, _), width in zip(spans, widths, strict=True)
            ),
            origin,
        )
        for origin, _ in spans
    )
    if cover >= 360:
        return -180.0, 180.0
    return start, _wrap(start + cover)


def bbox_to_polygon(boxes: list[list[float]]) -> dict[str, Any]:
    """GeoJSON geometry for one or more bounding boxes.

    Several boxes are disjoint coverage of one resource, and a box crossing
    the antimeridian is two rings (RFC 7946), so anything but a single simple
    box is a MultiPolygon. Drawing the union instead would claim the gaps
    between the boxes, which no data covers.
    """
    parts = []
    for box in boxes:
        west, south, east, north = _xy(box)
        if crosses_antimeridian(box):
            parts.append([_ring(west, south, 180.0, north)])
            parts.append([_ring(-180.0, south, east, north)])
        else:
            parts.append([_ring(west, south, east, north)])
    if len(parts) == 1:
        return {"type": "Polygon", "coordinates": parts[0]}
    return {"type": "MultiPolygon", "coordinates": parts}


def geometry(record: CDHRecord) -> dict[str, Any] | None:
    """The record's footprint: every authored box, not their union.

    The Item's ``bbox`` stays the union - RFC 7946 §5 defines it as the bounds
    of the geometry - so the over-claim is confined to the box, which is
    inherent to any footprint that is not a rectangle.
    """
    boxes = record.spatial.bbox if record.spatial else []
    return bbox_to_polygon(boxes) if boxes else None


def _ring(xmin: float, ymin: float, xmax: float, ymax: float) -> list[list[float]]:
    return [
        [xmin, ymin],
        [xmax, ymin],
        [xmax, ymax],
        [xmin, ymax],
        [xmin, ymin],
    ]


def bbox_union(boxes: list[list[float]]) -> list[float]:
    """Overall extent of a set of boxes; the standard derives it here rather
    than having it authored."""
    corners = [_xy(b) for b in boxes]
    west, east = _lon_union([(c[0], c[2]) for c in corners])
    south = min(c[1] for c in corners)
    north = max(c[3] for c in corners)
    boxes_3d = [b for b in boxes if len(b) == 6]
    if boxes_3d:
        min_z = min(b[2] for b in boxes_3d)
        max_z = max(b[5] for b in boxes_3d)
        return [west, south, min_z, east, north, max_z]
    return [west, south, east, north]


def first_bbox(record: CDHRecord) -> list[float] | None:
    """The overall extent, or None when the record has no spatial extent."""
    if not (record.spatial and record.spatial.bbox):
        return None
    return bbox_union(record.spatial.bbox)
