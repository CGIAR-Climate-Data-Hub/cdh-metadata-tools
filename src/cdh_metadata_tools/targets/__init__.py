"""Targets: one module or package for each form a record can be published in.

A target exposes two functions, both taking a checked record (see `io.load`):

- `convert(record: dict) -> dict`: the record in that form.
- `summary(record: dict, folder: Path) -> dict`: what the target would publish, as a
  few counts for `metadata-tools info`. `folder` is where the record file lives.

Both raise Unsupported when the target has no form for the record, and any other
ValueError when the record is at fault.
"""

from importlib import import_module
from pathlib import Path
from pkgutil import iter_modules


class Unsupported(ValueError):
    """The target has no form for this record. `build` leaves it out and carries on."""


TARGETS = sorted(module.name for module in iter_modules(__path__))


def convert(record: dict, target: str = "stac") -> dict:
    """Convert a record with the module named `target`."""
    return import_module(f"{__name__}.{target}").convert(record)


def summary(record: dict, folder: Path, target: str = "stac") -> dict:
    """What the module named `target` would publish from a record."""
    return import_module(f"{__name__}.{target}").summary(record, folder)
