"""The STAC target. Rules live in the standard's mapping-stac.md."""

from .collection import convert, summary, to_collection

__all__ = ["convert", "summary", "to_collection"]
