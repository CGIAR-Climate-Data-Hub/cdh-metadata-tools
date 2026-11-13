"""The fields that go on one asset: what it holds, where else it is, and how big (mapping-stac.md 4.4, 5)."""

import math
import re
import unicodedata
from decimal import Decimal

import pystac
from pystac.extensions.classification import ClassificationExtension
from pystac.extensions.file import FileExtension
from pystac.extensions.projection import ProjectionExtension

from .common import proj_code
from .extensions import AlternateAssets
from .processing import add_steps
from .structures import add_structures, physical, pick
from .template import structures_of


def describe(
    target: pystac.Asset | pystac.ItemAssetDefinition,
    record: dict,
    entry: dict,
    held: list | None = None,
) -> None:
    """Add the fields that describe what a data entry holds.

    Its structures as a datacube or a table, the record's `proj:code`, its own processing
    steps, and for a raster file its band fields.
    `held` names the variables one file of the entry holds, when its files are split on them.
    `target` must already belong to its Collection, so pystac can declare the extension there.
    """
    add_structures(target, record, entry)
    if code := proj_code(record):
        ProjectionExtension.ext(target, add_if_missing=True).code = code
    if isinstance(target, pystac.Asset):
        add_bands(target, record, entry, held)
    add_steps(target, record, entry)


def add_alternates(asset: pystac.Asset, locations: list[dict], path: str = "") -> None:
    """Add the locations after the first as alternate hrefs (mapping-stac.md 5.1).

    `path` is appended to each, for one file of a templated entry.
    `asset` must already belong to its Collection or Item.
    """
    alternate = {}
    for number, location in enumerate(locations[1:], start=1):
        # Keyed by the location's title: "S3" gives `s3`. A repeated title gets its number
        key = location.get("title", f"alt-{number}").lower()
        if key in alternate:
            key = f"{key}-{number}"
        alternate[key] = {"href": location["url"] + path}
        if "title" in location:
            alternate[key]["title"] = location["title"]
    if alternate:
        asset.extra_fields["alternate"] = alternate
        AlternateAssets.ensure_owner_has_extension(asset, add_if_missing=True)


def add_file_size(asset: pystac.Asset, entry: dict) -> None:
    """Set `file:size` in bytes. `asset` must already belong to its Collection or Item."""
    if "file_size" not in entry:
        return
    # Units are powers of 1000, rounded up to whole bytes: "31.1 MB" is 31100000
    text = str(entry["file_size"])
    number = text.rstrip("BKMGTP ")
    unit = text[len(number) :].strip() or "B"
    scale = 1000 ** ["B", "KB", "MB", "GB", "TB", "PB"].index(unit)
    size = math.ceil(Decimal(number) * scale)
    FileExtension.ext(asset, add_if_missing=True).size = size


def add_bands(
    asset: pystac.Asset, record: dict, entry: dict, held: list | None = None
) -> None:
    """Describe a raster file with the STAC 1.1 band fields (mapping-stac.md 4.4).

    `held` names the variables this file holds, when the entry's files are split on them.
    One variable describes the whole file, so its fields sit on the asset: the file may
    hold many bands of it, one per crop say, and a `bands` list would claim a count.
    Several variables are one band each. Integer categories go wherever the variable does.
    """
    if not (asset.media_type or "").startswith("image/"):
        return
    variables = {
        variable["name"]: variable
        for structure in structures_of(record, entry)
        for variable in structure.get("variables", [])
        if held is None or variable["name"] in held
    }
    if len(variables) == 1:
        (variable,) = variables.values()
        asset.extra_fields.update(physical(variable) | _classes(variable))
    elif variables:
        asset.extra_fields["bands"] = [
            pick(variable, "name", "description")
            | physical(variable)
            | _classes(variable)
            for variable in variables.values()
        ]
    if any(map(_classes, variables.values())):
        ClassificationExtension.ensure_owner_has_extension(asset, add_if_missing=True)


def _classes(variable: dict) -> dict:
    """Integer `categories` as classification classes. Other codes stay in a sidecar."""
    categories = variable.get("categories", [])
    if not categories or not all(isinstance(c["value"], int) for c in categories):
        return {}
    classes = []
    for category in categories:
        # The class name is the label cut down to ASCII letters, digits, `_` and `-`
        label = unicodedata.normalize("NFKD", category["label"])
        name = re.sub(r"[^0-9A-Za-z_-]+", "_", label.encode("ascii", "ignore").decode())
        name = name.strip("_") or str(category["value"])
        named = {"value": category["value"], "name": name, "title": category["label"]}
        classes.append(named | pick(category, "description"))
    return {"classification:classes": classes}
