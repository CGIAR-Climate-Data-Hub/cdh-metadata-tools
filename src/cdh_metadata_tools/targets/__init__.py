"""Targets: one module or package for each form a record can be published in.

A target exposes two functions, both taking a checked record (see `io.load`):

- `convert(record: dict) -> dict`: the record in that form.
- `summary(record: dict, folder: Path) -> dict`: what the target would publish, as a
  few counts for `metadata-tools info`. `folder` is where the record file lives.

Both raise ValueError when the target cannot hold the record.

`get` reads a nested field of a record, for any target to use.
"""

from importlib import import_module
from pathlib import Path
from pkgutil import iter_modules

TARGETS = sorted(module.name for module in iter_modules(__path__))


def convert(record: dict, target: str = "stac") -> dict:
    """Convert a record with the module named `target`."""
    return import_module(f"{__name__}.{target}").convert(record)


def summary(record: dict, folder: Path, target: str = "stac") -> dict:
    """What the module named `target` would publish from a record."""
    return import_module(f"{__name__}.{target}").summary(record, folder)


def get(record: dict, path: str):
    """Look up a dotted path such as "spatial.bbox". None if any part is missing."""
    value = record
    for key in path.split("."):
        value = value.get(key) if isinstance(value, dict) else None
    return value
