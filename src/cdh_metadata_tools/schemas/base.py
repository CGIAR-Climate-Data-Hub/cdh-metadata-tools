"""Base class for output schemas.

Mirrors ``pygeometa.schemas.base.BaseOutputSchema``: each target format is a
subclass that implements :meth:`encode` (record -> dict). :meth:`write`
serializes that dict to a string, using ``orjson`` for speed.
"""

from __future__ import annotations

import calendar
from abc import ABC, abstractmethod
from typing import Any

import orjson

from cdh_metadata_tools.model import CDHRecord


class BaseOutputSchema(ABC):
    #: short identifier used on the CLI (``--schema <name>``)
    name: str = ""
    #: human-readable description, shown by ``metadata-tools schemas``
    description: str = ""
    #: output encoding; only ``json`` is supported today
    outputformat: str = "json"

    @abstractmethod
    def encode(self, record: CDHRecord) -> dict[str, Any]:
        """Map a CDH record to this format's native dict representation."""
        raise NotImplementedError

    def write(self, record: CDHRecord, *, indent: bool = True) -> str:
        """Serialize :meth:`encode` output to a JSON string."""
        option = orjson.OPT_INDENT_2 if indent else 0
        return orjson.dumps(self.encode(record), option=option).decode("utf-8")


def bbox_to_polygon(bbox: list[float]) -> dict[str, Any]:
    """GeoJSON Polygon from a ``[xmin, ymin, xmax, ymax]`` box."""
    xmin, ymin, xmax, ymax = bbox[:4]
    return {
        "type": "Polygon",
        "coordinates": [
            [
                [xmin, ymin],
                [xmax, ymin],
                [xmax, ymax],
                [xmin, ymax],
                [xmin, ymin],
            ]
        ],
    }


def first_bbox(record: CDHRecord) -> list[float] | None:
    """Normalize ``spatial.bbox`` (single box or list of boxes) to one box."""
    if not (record.spatial and record.spatial.bbox):
        return None
    bbox = record.spatial.bbox
    if bbox and isinstance(bbox[0], (list, tuple)):
        return list(bbox[0])
    return list(bbox)


# CDH controlled-vocabulary scheme URIs (see cdh-metadata-standard/vocab).
_VOCAB_BASE = "https://cgiar-climate-data-hub.github.io/cdh-metadata-standard/vocab"
DOMAIN_SCHEME = f"{_VOCAB_BASE}/domain.json"
COMMODITY_SCHEME = f"{_VOCAB_BASE}/commodity.json"


def build_themes(record: CDHRecord) -> list[dict[str, Any]]:
    """Themes model shared by STAC (Themes ext) and OGC Records.

    Per the crosswalk, ``themes`` is *encoder output only*: it is generated
    from ``cdh.domain``, ``commodities`` and linked-keyword entries
    (``{term, scheme, uri}``), grouped by scheme. Each theme is
    ``{"scheme": <uri>, "concepts": [{"id": ...}, ...]}``.
    """
    themes: list[dict[str, Any]] = []

    if record.cdh and record.cdh.domain:
        themes.append(
            {
                "scheme": DOMAIN_SCHEME,
                "concepts": [{"id": d} for d in record.cdh.domain],
            }
        )
    if record.commodities:
        themes.append(
            {
                "scheme": COMMODITY_SCHEME,
                "concepts": [{"id": c} for c in record.commodities],
            }
        )

    # linked keywords grouped by their scheme
    by_scheme: dict[str, list[dict[str, str]]] = {}
    for kw in record.keywords:
        if isinstance(kw, dict) and kw.get("scheme"):
            concept_id = kw.get("uri") or kw.get("term")
            if concept_id:
                by_scheme.setdefault(kw["scheme"], []).append({"id": concept_id})
    for scheme, concepts in by_scheme.items():
        themes.append({"scheme": scheme, "concepts": concepts})

    return themes


def to_rfc3339(value: Any, *, end: bool = False) -> str | None:
    """Expand a reduced-precision ISO 8601 date to a full RFC 3339 timestamp.

    STAC requires ``datetime`` and temporal intervals to be RFC 3339 (or null),
    so ``"2020"`` / ``"2020-06"`` must expand. ``end=True`` returns the
    *inclusive* end of the period (e.g. ``"2020"`` -> ``2020-12-31T23:59:59Z``);
    otherwise the period start (``2020-01-01T00:00:00Z``). Values that already
    contain a time component are passed through unchanged; empty/None -> None.
    """
    if value in (None, ""):
        return None
    s = str(value)
    if "T" in s:  # already a datetime
        return s
    parts = s.split("-")
    try:
        year = int(parts[0])
    except ValueError:
        return s  # not a date we recognize; leave it to the validator
    if not end:
        month = int(parts[1]) if len(parts) > 1 else 1
        day = int(parts[2]) if len(parts) > 2 else 1
        return f"{year:04d}-{month:02d}-{day:02d}T00:00:00Z"
    if len(parts) == 1:
        month, day = 12, 31
    elif len(parts) == 2:
        month = int(parts[1])
        day = calendar.monthrange(year, month)[1]
    else:
        month, day = int(parts[1]), int(parts[2])
    return f"{year:04d}-{month:02d}-{day:02d}T23:59:59Z"
