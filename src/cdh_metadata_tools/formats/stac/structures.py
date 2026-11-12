"""What a data entry holds, as datacube, table, projection and band fields (mapping-stac.md 4.3, 4.4)."""

import math
import re
import unicodedata

import pystac
from pystac.extensions.classification import ClassificationExtension
from pystac.extensions.datacube import DatacubeExtension, Dimension, Variable
from pystac.extensions.projection import ProjectionExtension
from pystac.extensions.table import Column, TableExtension
from pystac.utils import datetime_to_str

from .common import footprint, interval, period, proj_code
from .processing import add_steps
from .template import structures_of

# The only `data_type` values the datacube extension accepts
NUMERIC_TYPES = {
    *("int8", "int16", "int32", "int64", "uint8", "uint16", "uint32", "uint64"),
    *("float16", "float32", "float64", "cint16", "cint32", "cfloat32", "cfloat64"),
}


class Datacube(DatacubeExtension):
    """pystac's datacube extension, declared as v2.3.0.

    pystac 1.16 pins v2.2.0, whose schema does not check `nodata` or `data_type` on variables.
    Drop this class once pystac declares v2.3.0 itself.
    """

    @classmethod
    def get_schema_uri(cls) -> str:
        return "https://stac-extensions.github.io/datacube/v2.3.0/schema.json"


def describe(
    target: pystac.Asset | pystac.ItemAssetDefinition,
    record: dict,
    entry: dict,
    held: list | None = None,
) -> None:
    """Add the fields that describe what a data entry holds: a datacube or a table.

    An entry holding any structure with a gridded x/y axis is a datacube, and all its
    structures go there. Otherwise it is a table. Nothing is added when it has no structures.
    Every entry also gets the record's `proj:code` and its own processing steps, and a
    raster file its band fields.
    `held` names the variables one file of the entry holds, when its files are split on them.
    `target` must already belong to its Collection, so pystac can declare the extension there.
    """
    structures = structures_of(record, entry)
    dimensions = [
        d for structure in structures for d in structure.get("dimensions", [])
    ]
    if any(d["type"] in ("xy", "x", "y") and "step" in d for d in dimensions):
        _cube(target, structures, record, footprint(record, entry))
    else:
        _table(target, structures)
    if code := proj_code(record):
        ProjectionExtension.ext(target, add_if_missing=True).code = code
    if isinstance(target, pystac.Asset):
        add_bands(target, record, entry, held)
    add_steps(target, record, entry)


def _cube(target, structures: list[dict], record: dict, box: list[float]) -> None:
    dimensions: dict[str, Dimension] = {}
    variables: dict[str, Variable] = {}
    for structure in structures:
        names = []
        for dimension in structure.get("dimensions", []):
            members = _dimension(dimension, record, box)
            names += members
            for name, member in members.items():
                # A dimension name shared by two structures is written once
                dimensions.setdefault(name, Dimension.from_dict(member))
        for variable in structure.get("variables", []):
            # Each variable lists the dimensions of its own structure
            variables[variable["name"]] = Variable(_variable(variable, names))
    Datacube.ext(target, add_if_missing=True).apply(dimensions, variables)


def _table(target, structures: list[dict]) -> None:
    """Dimensions and variables both become columns. The geometry column is named, not listed."""
    columns: dict[str, Column] = {}
    for structure in structures:
        for field in [
            *structure.get("dimensions", []),
            *structure.get("variables", []),
        ]:
            column = _pick(field, "name", "description")
            if "data_type" in field:
                column["type"] = field["data_type"]
            columns.setdefault(field["name"], Column(column))
    geometry = next(
        (s["geometry_column"] for s in structures if "geometry_column" in s), None
    )
    if columns or geometry:
        table = TableExtension.ext(target, add_if_missing=True)
        table.columns = list(columns.values()) or None
        table.primary_geometry = geometry


def _pick(source: dict, *keys: str) -> dict:
    return {key: source[key] for key in keys if key in source}


def _dimension(dimension: dict, record: dict, box: list[float]) -> dict[str, dict]:
    """One CDH dimension as datacube members. `xy` becomes two, named x and y."""
    kind, name = dimension["type"], dimension["name"]

    if kind in ("xy", "x", "y"):
        west, south, east, north = box
        members = {}
        for axis in ["x", "y"] if kind == "xy" else [kind]:
            # The box is in degrees. A projected grid needs an authored `extent`
            derived = [west, east] if axis == "x" else [south, north]
            members[axis if kind == "xy" else name] = {
                "type": "spatial",
                "axis": axis,
                "extent": dimension.get("extent", derived),
                **_pick(dimension, "step", "unit", "description"),
            }
        return members

    if kind == "temporal":
        # The extent is derived: from the values, the authored extent, or the record's coverage
        ends = dimension.get("values") or dimension.get("extent")
        start, end = (
            (period(ends[0])[0], period(ends[-1])[1]) if ends else interval(record)
        )
        extent = [moment and datetime_to_str(moment) for moment in (start, end)]
        member = {"type": "temporal", "extent": extent}
        return {name: member | _pick(dimension, "values", "step", "description")}

    values = dimension.get("values") or [
        c["value"] for c in dimension.get("categories", [])
    ]
    member = {"type": "spatial", "axis": "z"} if kind == "z" else {"type": kind}
    if not values:
        member["extent"] = [None, None]  # bounds unknown
    elif all(isinstance(value, int | float) for value in values):
        member["extent"] = [min(values), max(values)]
    if values:
        member["values"] = values
    return {name: member | _pick(dimension, "unit", "reference_system", "description")}


def _variable(variable: dict, dimensions: list[str]) -> dict:
    member = {"dimensions": dimensions, "type": "data"}
    return member | _pick(variable, "description") | _physical(variable)


def _physical(variable: dict) -> dict:
    """A variable's unit, numeric type and fill value, as datacube and STAC bands spell them."""
    fields = _pick(variable, "unit")
    if variable.get("data_type") in NUMERIC_TYPES:
        fields["data_type"] = variable["data_type"]
    if "nodata" in variable:
        nodata = variable["nodata"]
        # JSON has no NaN or infinity, so STAC spells them as strings
        if isinstance(nodata, str) or not math.isfinite(nodata):
            nodata = str(nodata).lower()
        fields["nodata"] = nodata
    return fields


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
        asset.extra_fields.update(_physical(variable) | _classes(variable))
    elif variables:
        asset.extra_fields["bands"] = [
            _pick(variable, "name", "description")
            | _physical(variable)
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
        classes.append(named | _pick(category, "description"))
    return {"classification:classes": classes}
