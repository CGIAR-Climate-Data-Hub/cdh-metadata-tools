"""Base class for output schemas.

Mirrors ``pygeometa.schemas.base.BaseOutputSchema``: each target format is a
subclass that implements :meth:`encode` (record -> dict). :meth:`write`
serializes that dict to a string, using ``orjson`` for speed.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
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

    def write(self, record: CDHRecord) -> str:
        return orjson.dumps(self.encode(record), option=orjson.OPT_INDENT_2).decode()

    def save(self, record: CDHRecord, dest: Path, *, validate: bool = True) -> None:
        """Write this record's output to ``dest``, a ``.json`` file or a directory.

        The single way to produce output. STAC overrides it to write the whole
        graph and to honour ``validate``.
        """
        if dest.suffix != ".json":
            dest.mkdir(parents=True, exist_ok=True)
            dest = dest / f"{record.id}.json"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(self.write(record) + "\n", encoding="utf-8")
