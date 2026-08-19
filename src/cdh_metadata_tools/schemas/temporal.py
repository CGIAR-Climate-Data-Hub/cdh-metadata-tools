"""Temporal extents, shared by both output formats.

CDH authors reduced-precision dates ("2020", "2020-06"); STAC and OGC both
want full timestamps, so expansion happens once here.
"""

from __future__ import annotations

import calendar
from datetime import UTC, datetime
from typing import Any

from pystac.utils import datetime_to_str, str_to_datetime

from cdh_metadata_tools.model import CDHRecord


def to_datetime(value: Any, *, end: bool = False) -> datetime | None:
    """Expand a reduced-precision date ("2020", "2020-06") to a UTC datetime.

    ``end=True`` gives the inclusive end of the period, otherwise its start.
    """
    if value in (None, ""):
        return None
    s = str(value)
    if "T" in s:
        return str_to_datetime(s)
    parts = s.split("-")
    try:
        year = int(parts[0])
    except ValueError:
        return None
    month = int(parts[1]) if len(parts) > 1 else (12 if end else 1)
    if len(parts) > 2:
        day = int(parts[2])
    else:
        day = calendar.monthrange(year, month)[1] if end else 1
    clock = (23, 59, 59) if end else (0, 0, 0)
    return datetime(year, month, day, *clock, tzinfo=UTC)


def to_rfc3339(value: Any, *, end: bool = False) -> str | None:
    """RFC 3339 form of :func:`to_datetime`; unrecognized values pass through."""
    if value in (None, ""):
        return None
    if "T" in str(value):
        return str(value)
    dt = to_datetime(value, end=end)
    return datetime_to_str(dt) if dt else str(value)


def coverage(record: CDHRecord) -> tuple[datetime | None, datetime | None]:
    """The record's temporal extent as ``(start, end)``.

    A single ``date`` covers its whole period; ``start_date``/``end_date`` are
    taken as given. Either end may be None when the record does not say.
    """
    t = record.temporal
    if not t:
        return None, None
    if t.date:
        return to_datetime(t.date), to_datetime(t.date, end=True)
    return to_datetime(t.start_date), to_datetime(t.end_date, end=True)
