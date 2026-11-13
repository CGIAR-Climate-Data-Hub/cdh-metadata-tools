"""Output formats: one module or package each.

A format exposes two functions, both taking a checked record (see `io.load`):

- `convert(record: dict) -> dict`: the record in that format.
- `summary(record: dict, folder: Path) -> dict`: what the format would publish, as a
  few counts for `metadata-tools info`. `folder` is where the record file lives.

Both raise ValueError when the format cannot hold the record.

`get` reads a nested field of a record, for any format to use.
"""

from importlib import import_module
from pathlib import Path
from pkgutil import iter_modules

FORMATS = sorted(module.name for module in iter_modules(__path__))


def convert(record: dict, fmt: str = "stac") -> dict:
    """Convert a record with the module named `fmt`."""
    return import_module(f"{__name__}.{fmt}").convert(record)


def summary(record: dict, folder: Path, fmt: str = "stac") -> dict:
    """What the module named `fmt` would publish from a record."""
    return import_module(f"{__name__}.{fmt}").summary(record, folder)


def get(record: dict, path: str):
    """Look up a dotted path such as "spatial.bbox". None if any part is missing."""
    value = record
    for key in path.split("."):
        value = value.get(key) if isinstance(value, dict) else None
    return value
