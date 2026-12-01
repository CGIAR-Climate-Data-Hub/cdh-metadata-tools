"""Build a static STAC catalog from a folder of CDH records.

Layout: <out>/catalog.json, <out>/<id>/collection.json, <out>/<id>/items/<item_id>.json.
A collection with many Items has one <out>/<id>/items.parquet in place of the items folder.
Paths are flat, so a record's URL follows from its id alone.
"""

import logging
import shutil
from pathlib import Path

import pystac
import rustac
from pystac.layout import TemplateLayoutStrategy

from cdh_metadata_tools.io import load
from cdh_metadata_tools.targets import Unsupported

from .collection import to_collection
from .items import to_items

log = logging.getLogger(__name__)

# One folder for all of a collection's Items. They have no files of their own to sit beside
ITEM_LAYOUT = TemplateLayoutStrategy(item_template="items/${id}.json")

# More Items than this are written as one STAC GeoParquet file. A daily series as JSON is
# megabytes of links in its Collection and tens of thousands of files to upload
PARQUET_OVER = 1000


def build(
    records_dir: Path,
    out_dir: Path,
    base_url: str | None = None,
    *,
    catalog: Path | None = None,
    absolute: bool = False,
    validate: bool = True,
    schema_file: Path | None = None,
) -> list[str]:
    """Make `out_dir` the catalog of the records in `records_dir`. Returns the ids built.

    Every collection is rebuilt on every run, so the output always matches the records
    and no state is kept. Upload with a tool that compares contents, such as
    `rclone sync --checksum`, to send only the files that changed.

    `catalog` is a STAC Catalog JSON file to use as the root: its id, title, description,
    and any extra fields or links are kept.

    Links inside the catalog are relative, so the output can be hosted anywhere. With a
    `base_url` the root also states its address. Without one nothing does, which suits a
    catalog opened from disk. `absolute` writes every link as a full URL.

    `validate` checks the root, every Collection and the first Item of each data entry
    against the STAC schemas, which are downloaded. `schema_file` is a local CDH JSON Schema
    to check the records against. A build with no network needs it and `validate=False`.
    """
    if absolute and not base_url:
        raise ValueError("absolute links need a base URL")
    published = bool(base_url)
    # Without an address the folder itself is the base. It is used to work out relative
    # links and is never written
    base_url = base_url.rstrip("/") if base_url else out_dir.resolve().as_posix()
    root = _root(catalog, f"{base_url}/catalog.json")
    # pystac turns links relative or absolute when it saves, from this one setting
    if absolute:
        root.catalog_type = pystac.CatalogType.ABSOLUTE_PUBLISHED
    elif published:
        root.catalog_type = pystac.CatalogType.RELATIVE_PUBLISHED
    else:
        root.catalog_type = pystac.CatalogType.SELF_CONTAINED
    if validate:
        root.validate()

    paths = sorted(records_dir.glob("*/*.yaml"))
    if not paths:
        # A mistyped folder would otherwise build an empty catalog and call it a success
        raise ValueError(
            f"{records_dir}: no records found, expected <name>/<name>.yaml"
        )
    built = []
    for path in paths:
        record = load(path, schema_file)
        try:
            _write(record, path.parent, root, out_dir / record["id"], validate)
        except Unsupported as error:
            # Any other fault in a record stops the build here, before the root is
            # written or a stale collection removed, so it cannot unpublish a dataset
            log.warning("skipped %s", error)
            continue
        built.append(record["id"])

    # A collection whose record is gone, or can no longer be encoded, is removed.
    # Folders that are not collections are left alone.
    for stale in out_dir.glob("*/collection.json"):
        if stale.parent.name not in built:
            shutil.rmtree(stale.parent)
    root.save_object(
        include_self_link=published, dest_href=str(out_dir / "catalog.json")
    )
    return built


def _write(
    record: dict,
    folder: Path,
    root: pystac.Catalog,
    out: Path,
    validate: bool,
) -> None:
    """Convert one record and replace its output folder.

    Raises before anything is written: Unsupported if STAC has no form for the record,
    any other ValueError if the record is at fault.
    """
    collection = to_collection(record)
    items = to_items(record, folder, validate=validate)
    side_files = _side_files(record, folder)
    # add_child links the two and gives the Collection its address, <root>/<id>/collection.json.
    # It comes before the Items: pystac finds a self link by scanning all links.
    # NOTE: every collection hangs off the root. `parent` and version links come later
    root.add_child(collection, title=record["title"])
    url = collection.self_href.removesuffix("/collection.json")
    in_parquet = len(items) > PARQUET_OVER
    if in_parquet:
        # One link to the file stands in for a link to each Item
        title = "STAC GeoParquet of this collection's Items"
        media_type = pystac.MediaType.VND_APACHE_PARQUET
        link = pystac.Link("items", f"{url}/items.parquet", media_type, title)
        collection.add_link(link)
        # Also an asset, as an authored stac-geoparquet index is. STAC Browser lists
        # assets but hides an `items` link
        asset = pystac.Asset("./items.parquet", title, None, media_type, ["file_index"])
        collection.add_asset("stac-geoparquet", asset)
        for item in items:
            item.collection_id = collection.id
    else:
        collection.add_items(items, strategy=ITEM_LAYOUT)
    absolute = not root.is_relative()
    if absolute:
        # Links to side files are relative in the record. pystac resolves them here
        collection.make_asset_hrefs_absolute()
        for link in collection.get_links("describedby") + collection.get_links("items"):
            link.target = link.get_absolute_href() or link.target
    if validate:
        collection.validate()

    shutil.rmtree(out, ignore_errors=True)
    # Side files go beside the collection, so the record's relative hrefs still resolve
    for path in side_files:
        (out / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(folder / path, out / path)
    for stac_object in [collection] if in_parquet else [collection, *items]:
        path = out / stac_object.self_href.removeprefix(f"{url}/")
        # In a relative catalog only the root says where it lives
        stac_object.save_object(include_self_link=absolute, dest_href=str(path))
    if in_parquet:
        # Resolved, because rustac refuses a path with `..` in it
        rustac.write_sync(str((out / "items.parquet").resolve()), _rows(items))


def _rows(items: list[pystac.Item]) -> list[dict]:
    """Items as GeoParquet rows."""
    rows = [item.to_dict() for item in items]
    for row in rows:
        for asset in row["assets"].values():
            for band in [asset, *asset.get("bands", [])]:
                # NOTE: rustac stores a fill value as a number only. NaN and infinity, which
                # JSON spells as text, stay on the Collection, in `cube:variables`
                if isinstance(band.get("nodata"), str):
                    del band["nodata"]
    return rows


def _side_files(record: dict, folder: Path) -> list[str]:
    """The files beside a record that it points at with a relative location."""
    entries = record["data"] + record.get("additional_assets", [])
    indexes = [index for entry in entries for index in entry.get("file_index", [])]
    paths = [
        location["url"]
        for holder in entries + indexes
        for location in holder.get("locations", [])
        if "://" not in location["url"]
    ]
    for path in paths:
        source = (folder / path).resolve()
        if not source.is_file() or not source.is_relative_to(folder.resolve()):
            raise ValueError(
                f"{record['id']}: '{path}' is not a file beside the record"
            )
    return paths


def _root(catalog: Path | None, href: str) -> pystac.Catalog:
    """The root catalog: the deployment's own file, or a plain default."""
    if catalog is None:
        return pystac.Catalog(
            "catalog", "Datasets converted from metadata records", href=href
        )
    root = pystac.Catalog.from_file(str(catalog))
    # Keep the author's links. Navigation links are rebuilt on every run
    root.remove_hierarchical_links()
    root.set_self_href(href)
    root.set_root(root)
    return root
