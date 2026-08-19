"""Errors the CLI reports rather than traces."""

from __future__ import annotations


class RecordError(ValueError):
    """A record cannot be encoded as asked.

    An authoring problem the caller can fix, not a bug in the encoder - the
    CLI prints these plainly, so anything else stays a traceback.
    """
