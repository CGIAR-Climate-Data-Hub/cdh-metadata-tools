"""Expand an `href_template` into the files it describes (standard.md 5.7, 5.8)."""

import re
from datetime import date, timedelta
from itertools import product
from typing import NamedTuple

TOKEN = re.compile(r"\{(\w+)(?::([^}]+))?\}")


class File(NamedTuple):
    """One file of a data entry."""

    key: str  # unique within the entry; used in Item ids and asset keys
    href: str  # relative to the entry's location until the caller joins the two
    # the values the file holds on each axis the files are split on
    coords: dict[str, list]

    @property
    def position(self) -> dict:
        """The one value the file holds on each axis. An axis it spans is left out."""
        return {name: held[0] for name, held in self.coords.items() if len(held) == 1}


def structures_of(record: dict, entry: dict) -> list[dict]:
    """The structures a data entry holds. Without `structures` it holds them all."""
    names = entry.get("structures")
    return [
        s for s in record.get("structures", []) if names is None or s["name"] in names
    ]


def expand(template: str, structures: list[dict]) -> list[File]:
    """Render a template once per structure. Returns one File per distinct path.

    A file holds several values on an axis only when a coarse date format, such as
    `{date:%Y}` on a daily axis, groups them into it.
    """
    # token name -> the date formats it is written with ("" when it has none)
    formats: dict[str, list[str]] = {}
    for name, fmt in TOKEN.findall(template):
        formats.setdefault(name, []).append(fmt)

    held: dict[str, dict[str, list]] = {}  # path -> coords
    for structure in structures:
        for position in _positions(structure, list(formats)):
            coords = held.setdefault(
                _fill(template, position), {name: [] for name in formats}
            )
            for name, value in position.items():
                if value not in coords[name]:
                    coords[name].append(value)
    return [File(_key(coords, formats), path, coords) for path, coords in held.items()]


def axis_values(dimension: dict) -> list:
    """The values along a dimension, enumerated from `extent` + `step` on a regular time axis."""
    if "values" in dimension:
        return dimension["values"]
    if "categories" in dimension:
        return [category["value"] for category in dimension["categories"]]
    if "extent" not in dimension or dimension.get("type") != "temporal":
        raise ValueError(f"dimension '{dimension['name']}' lists no values to expand")

    first, last = dimension["extent"]
    step = re.fullmatch(r"P([1-9]\d*)([YMWD])", dimension.get("step", ""))
    if not step or len(first) > 10:
        # NOTE: sub-daily axes are not enumerated; add when a record needs one
        raise ValueError(
            f"dimension '{dimension['name']}' has no whole-day step to enumerate"
        )
    count, unit = int(step[1]), step[2]
    values, day = [], _date(first)
    while (value := day.isoformat()[: len(first)]) <= last:
        values.append(value)
        if unit in "DW":
            day += timedelta(days=count * (7 if unit == "W" else 1))
        else:
            months = day.year * 12 + day.month - 1 + count * (12 if unit == "Y" else 1)
            day = day.replace(year=months // 12, month=months % 12 + 1)
    return values


def _positions(structure: dict, tokens: list[str]) -> list[dict]:
    """Every combination of token values in one structure, each as {token: value}."""
    dimensions = {d["name"]: d for d in structure.get("dimensions", [])}
    axes = []
    for token in tokens:
        if token == "variable":
            axes.append(
                [variable["name"] for variable in structure.get("variables", [])]
            )
        elif token in dimensions:
            axes.append(axis_values(dimensions[token]))
        else:
            raise ValueError(
                f"token {{{token}}} is not a dimension of '{structure['name']}'"
            )
    return [
        dict(zip(tokens, combination, strict=True)) for combination in product(*axes)
    ]


def _fill(template: str, position: dict) -> str:
    """The template with each token replaced by its value at one position."""

    def render(match: re.Match) -> str:
        value, fmt = str(position[match[1]]), match[2]
        if not fmt:
            return value
        if len(value) < _precision(fmt):
            raise ValueError(f"format '{fmt}' is finer than the axis value '{value}'")
        return _date(value).strftime(fmt)

    return TOKEN.sub(render, template)


def _key(coords: dict[str, list], formats: dict[str, list[str]]) -> str:
    """A file's token values joined with `-`.

    A grouped date is cut to the precision its formats spell: 2020 for `{date:%Y}`.
    """
    parts = []
    for name, values in coords.items():
        value = str(values[0])
        if "" not in formats[name]:
            value = value[: max(_precision(fmt) for fmt in formats[name])]
        parts.append(value)
    return "-".join(parts)


def _date(value: str) -> date:
    """Start of a year, month, or day written as an ISO string."""
    return date.fromisoformat((value + "-01-01")[:10])


def _precision(fmt: str) -> int:
    """Length of the ISO date a strftime format spells."""
    return 10 if "%d" in fmt else 7 if "%m" in fmt else 4
