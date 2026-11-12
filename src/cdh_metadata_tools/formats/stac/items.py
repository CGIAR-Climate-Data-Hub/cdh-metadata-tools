"""Data entries that list many files, or have their own footprint, as STAC Items.

Rules: mapping-stac.md 5.1 (entry `spatial`), 5.2 (`href_template`), 5.4 (`cdh-inventory`).
Every such entry is first turned into a list of files, then the files are grouped into Items.
"""

import csv
import io
import logging
import re
from pathlib import Path, PurePosixPath
from urllib.request import urlopen

import pystac
from pystac.extensions.projection import ProjectionExtension

from cdh_metadata_tools.validation import FetchError

from .common import (
    add_alternates,
    add_file_size,
    cdh_extension,
    footprint,
    get,
    interval,
    kind,
    period,
    proj_code,
)
from .structures import add_bands
from .template import File, expand, structures_of

log = logging.getLogger(__name__)


def to_items(
    record: dict, folder: Path, *, validate: bool = False
) -> list[pystac.Item]:
    """Items for every data entry that needs them. `folder` is where the record file lives.

    An entry whose Items cannot be worked out is skipped with a warning.
    A failed download of an inventory raises FetchError, which stops the build.
    `validate` checks the first Item of each entry against the STAC schemas. One entry's
    Items all come from the same code path, and checking every Item of a daily series is slow.
    """
    items = []
    for entry in record.get("data", []):
        try:
            entry_items = _entry_items(record, entry, _files(record, entry, folder))
        except FetchError as error:
            raise FetchError(
                f"{record['id']}: data entry '{entry['name']}': {error}"
            ) from None
        except ValueError as error:
            log.warning(
                "%s: no Items for data entry '%s': %s",
                record["id"],
                entry["name"],
                error,
            )
            continue
        if validate and entry_items:
            entry_items[0].validate()
        items += entry_items
    ids = [item.id for item in items]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{record['id']}: two Items share an id")
    return items


def _files(record: dict, entry: dict, folder: Path) -> list[File]:
    """The files of an entry that is published as Items. Empty for any other entry."""
    base = entry["locations"][0]["url"] if entry.get("locations") else ""
    match kind(entry):
        case "template":
            files = expand(entry["href_template"], structures_of(record, entry))
            return [file._replace(href=base + file.href) for file in files]
        case "inventory":
            # Only the first inventory is read. Others are mirrors (mapping 5.4)
            formats = [index["format"] for index in entry["file_index"]]
            index = entry["file_index"][formats.index("cdh-inventory")]
            return _inventory(index["locations"][0]["url"], base, folder)
        case "footprint":
            return [File(entry["name"], base, {})]
    return []


def _inventory(url: str, base: str, folder: Path) -> list[File]:
    """Read a cdh-inventory CSV: one row per file, with its position on each axis."""
    remote = "://" in url
    try:
        if remote:
            with urlopen(url) as response:
                text = response.read().decode("utf-8-sig")
        else:
            text = (folder / url).read_text(encoding="utf-8-sig")
    except OSError as error:
        # A missing file beside the record is a fault in the record, so the entry is skipped.
        # A failed download may be the network, and skipping would drop the entry's Items.
        failure = FetchError if remote else ValueError
        raise failure(f"cannot read inventory {url}: {error}") from None
    files = []
    for row in csv.DictReader(io.StringIO(text)):
        href = row.pop("href")
        # ponytail: file:checksum (a multihash) is not emitted yet
        row.pop("checksum", None)
        relative = href.removeprefix(base) if base else href.rsplit("/", 1)[-1]
        key = _slug(str(PurePosixPath(relative).with_suffix("")))
        files.append(
            File(key, href, {name: [value] for name, value in row.items() if value})
        )
    return files


def _entry_items(record: dict, entry: dict, files: list[File]) -> list[pystac.Item]:
    if not files:
        return []
    time_axis = _time_axis(record, entry, files)
    base_id = _slug(f"{record['id']}-{entry['name']}")
    # A time axis gives one Item per file, because time-series tools index on Items.
    # Any other axis stays in one Item with one asset per file (mapping 5.2).
    if time_axis:
        return [
            _item(record, entry, f"{base_id}-{file.key}", [file], time_axis)
            for file in files
        ]
    return [_item(record, entry, base_id, files, None)]


def _time_axis(record: dict, entry: dict, files: list[File]) -> str | None:
    """The temporal dimension the files are split on, if there is one."""
    temporal = {
        dimension["name"]
        for structure in structures_of(record, entry)
        for dimension in structure.get("dimensions", [])
        if dimension.get("type") == "temporal"
    }
    split_on = temporal & {name for file in files for name in file.coords}
    if len(split_on) > 1:
        raise ValueError(f"files are split on several time axes: {sorted(split_on)}")
    return next(iter(split_on), None)


def _item(
    record: dict, entry: dict, item_id: str, files: list[File], time_axis: str | None
) -> pystac.Item:
    """One Item holding `files`. With a `time_axis` it holds one file and takes its time from it."""
    if time_axis:
        times = files[0].coords[time_axis]
        start, end = period(min(times))[0], period(max(times))[1]
    else:
        start, end = interval(record)
        if start is None or end is None:
            raise ValueError(
                "the record has no closed temporal extent to give the Item"
            )
    # A year, month, or day is an interval. Only an instant gets a `datetime`
    instant = start == end

    west, south, east, north = box = footprint(record, entry)
    ring = [[west, south], [east, south], [east, north], [west, north], [west, south]]

    # The Item lists every value its files span on each axis
    partition: dict[str, list] = {}
    for file in files:
        for name, values in file.coords.items():
            spanned = partition.setdefault(name, [])
            spanned += [value for value in values if value not in spanned]
    properties = {}
    if geography := get(entry, "spatial.geography"):
        properties["cgiar-cdh:geography"] = geography
    if partition:
        properties["cgiar-cdh:partition"] = partition

    item = pystac.Item(
        id=item_id,
        geometry={"type": "Polygon", "coordinates": [ring]},
        bbox=box,
        datetime=start if instant else None,
        start_datetime=None if instant else start,
        end_datetime=None if instant else end,
        properties=properties,
        stac_extensions=[cdh_extension(record)],
    )
    # Raster loaders read the projection from the Item, not from the Collection
    if code := proj_code(record):
        ProjectionExtension.ext(item, add_if_missing=True).code = code
    for file in files:
        # Each asset states the one value it holds. A lone asset's position is already
        # the Item's partition, so it is not repeated.
        position = {
            name: values[0] for name, values in file.coords.items() if len(values) == 1
        }
        asset = pystac.Asset(
            file.href, media_type=entry.get("media_type"), roles=["data"]
        )
        if position and len(files) > 1:
            asset.extra_fields["cgiar-cdh:partition"] = position
        item.add_asset(entry["name"] if time_axis else file.key, asset)
        # An inventory lists its own hrefs. Any other file sits under each location,
        # and `file_size` is the size of one file (standard.md 5.7)
        if kind(entry) != "inventory":
            add_file_size(asset, entry)
            path = file.href.removeprefix(entry["locations"][0]["url"])
            add_alternates(asset, entry["locations"], path)
        add_bands(asset, record, entry, file.coords.get("variable"))
    return item


def _slug(text: str) -> str:
    """Make text safe as an id and a file name."""
    return re.sub(r"[^\w.-]+", "-", text).strip("-")
