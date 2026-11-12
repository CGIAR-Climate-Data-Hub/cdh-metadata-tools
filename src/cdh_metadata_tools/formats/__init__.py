"""Output formats: one module or package each, exposing `convert(record: dict) -> dict`."""

from importlib import import_module
from pkgutil import iter_modules

FORMATS = sorted(module.name for module in iter_modules(__path__))


def convert(record: dict, fmt: str = "stac") -> dict:
    """Convert a checked record (see `io.load`) with the module named `fmt`."""
    return import_module(f"{__name__}.{fmt}").convert(record)
