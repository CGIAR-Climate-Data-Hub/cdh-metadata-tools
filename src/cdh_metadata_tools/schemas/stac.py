"""STAC output schema.

Per ``spec/mapping-stac.md`` §4.5, a CDH record serializes to a STAC
**Collection** (not a bare Item). Placement inside it is routed on media type:
a raster is a scene you find by space and time, so it becomes an Item, while a
store or table is opened whole and stays a Collection asset. ``href_template``
(§5.2) expands a raster over its cube axes as asset keys - splitting into Items
only on a temporal axis - and expands a store into a glob plus its files.

Built on the pystac object model, so declaring an extension and setting its
fields are the same action and cannot drift apart - including CDH's own
namespace, whose encoding schema rejects any ``cgiar-cdh:`` field it does not
define.
"""

from __future__ import annotations

import itertools
import re
import string
import unicodedata
import warnings
from datetime import datetime
from pathlib import Path
from typing import Any, NamedTuple

import pystac
from pystac.extensions.classification import Classification, ClassificationExtension
from pystac.extensions.datacube import Dimension, Variable
from pystac.extensions.raster import DataType, NoDataStrings, RasterBand
from pystac.extensions.scientific import Publication
from pystac.extensions.table import Column, TableExtension
from pystac.utils import datetime_to_str

from cdh_metadata_tools.errors import RecordError
from cdh_metadata_tools.extensions import (
    AlternateAssetsExtension,
    CDHExtension,
    ContactsExtension,
    ProcessingExtension,
    ThemesExtension,
)
from cdh_metadata_tools.model import Asset as CDHAsset
from cdh_metadata_tools.model import CDHRecord, DataAsset
from cdh_metadata_tools.schemas.base import BaseOutputSchema
from cdh_metadata_tools.schemas.common import (
    build_contacts,
    build_themes,
    citation_string,
    compact,
    describedby_links,
    doi,
    doi_url,
    keyword_term,
    predecessor_link,
    processing_chain,
    processing_links,
)
from cdh_metadata_tools.schemas.spatial import bbox_union, first_bbox, geometry
from cdh_metadata_tools.schemas.temporal import (
    coverage,
    to_datetime,
    to_rfc3339,
)

_PROVIDER_ROLES = {r.value for r in pystac.ProviderRole}


def _apply_cdh(
    owner: pystac.Collection | pystac.Item | pystac.Asset, fields: dict[str, Any]
) -> None:
    """Set CDH fields through the extension, so the URI is declared with them.

    Nothing is declared for a record carrying none: the schema is strict, and
    an empty claim is still a claim.
    """
    if fields:
        CDHExtension.ext(owner, add_if_missing=True).apply(**fields)


#: A table is a thing with columns. Zarr is a cube and is deliberately absent.
TABLE_MEDIA_TYPES = frozenset(
    {
        "application/vnd.apache.parquet",
        "application/x-parquet",
        "application/geopackage+sqlite3",
        "application/vnd.flatgeobuf",
        "text/csv",
    }
)


def _base_media_type(entry: CDHAsset) -> str:
    """The media type without its parameters (``; version=3``)."""
    return (entry.media_type or "").split(";")[0].strip().lower()


def is_table(entry: CDHAsset) -> bool:
    return _base_media_type(entry) in TABLE_MEDIA_TYPES


def is_raster(entry: CDHAsset) -> bool:
    """Rasters become Items, everything else stays a Collection asset.

    A scene is something you find by space and time; a Zarr store or a Parquet
    table is opened whole, and only Items are searchable (STACIT, odc-stac,
    stackstac and a stac-geoparquet mirror all read Items, never Collection
    assets).
    """
    return (entry.media_type or "").startswith("image/")


class STACOutputSchema(BaseOutputSchema):
    name = "stac"
    description = "SpatioTemporal Asset Catalog (STAC) Collection"
    outputformat = "json"

    def encode(self, record: CDHRecord) -> dict[str, Any]:
        """The Collection alone, without its Items - or the Item, for a record
        with no spatial extent (see :func:`build_item`).

        Templated assets live on the Items, so this is only the whole record
        when there are none - :meth:`write` is what enforces that.
        """
        if not record.is_geospatial:
            return build_item(record).to_dict(include_self_link=False)
        collection = build_collection(record)
        collection.remove_links("item")
        return collection.to_dict(include_self_link=False)

    def encode_items(self, record: CDHRecord) -> list[dict[str, Any]]:
        """The Collection's Items; a non-spatial record *is* its Item, so
        :meth:`encode` returns that one and this returns nothing."""
        if not record.is_geospatial:
            return []
        items = _anchored(record).get_items()
        return [i.to_dict(include_self_link=False) for i in items]

    def write(self, record: CDHRecord) -> str:
        """The Collection document, refused when Items would be left behind.

        Redirected stdout is a file like any other, so the rule has to be the
        same as for a ``.json`` destination.
        """
        if record.is_geospatial and _item_data(record):
            raise RecordError(
                f"record {record.id!r} has raster data, which becomes Items that a "
                "single document cannot carry; write to a directory instead"
            )
        return super().write(record)

    def save(self, record: CDHRecord, dest: Path, *, validate: bool = True) -> None:
        """Write the Collection and its Items as a self-contained tree.

        Validation fetches every declared extension schema, so ``validate``
        must be off to generate offline.
        """
        if not record.is_geospatial:
            # one unparented document; the base class knows where to put it
            if validate:
                build_item(record).validate()
            super().save(record, dest, validate=validate)
            return
        if dest.suffix == ".json":
            # write() refuses if the Items would be dropped
            text = self.write(record)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(text + "\n", encoding="utf-8")
            return
        collection = build_collection(record)
        # hrefs first: validation rejects the null links of an unanchored graph
        collection.normalize_hrefs(str(dest))
        if validate:
            collection.validate_all()
        collection.save(catalog_type=pystac.CatalogType.SELF_CONTAINED)


def build_item(record: CDHRecord) -> pystac.Item:
    """A record with no spatial extent, as one unlocated Item.

    A Collection cannot say "nowhere" - the spec requires real numbers in its
    extent - but an Item may carry a null geometry (RFC 7946 §3.2), so that is
    what a non-spatial record becomes. With no Collection there is nowhere else
    to put anything, so every entry rides on this Item.

    It comes out unparented: whichever catalogue adopts it sets the parent and
    collection links.
    """
    instant, start, end = _item_time(record)
    item = pystac.Item(
        id=record.id,
        geometry=None,
        bbox=None,
        datetime=instant,
        start_datetime=start,
        end_datetime=end,
        properties=compact(
            {
                "title": record.title,
                "description": record.description,
                "license": _license(record),
                "keywords": [keyword_term(k) for k in record.keywords],
                "providers": [p.to_dict() for p in _providers(record)],
            }
        ),
    )
    # an Item has no summaries, so those two stay plain fields - which is what
    # puts them in a stac-geoparquet column anyway
    _apply_cdh(item, {**_collection_fields(record), **_summaries(record)})
    if themes := build_themes(record):
        ThemesExtension.ext(item, add_if_missing=True).apply(themes)
    contacts = build_contacts([c for c in record.contact if _needs_contact(c)])
    if contacts:
        ContactsExtension.ext(item, add_if_missing=True).apply(contacts)

    _apply_processing(item, processing_chain(record, *record.data))
    item_built = _collection_assets(record)
    for built in item_built:
        item.add_asset(built.key, built.asset)
        _apply_asset_extensions(
            record,
            item,
            built.asset,
            built.entry,
            suffix=built.suffix,
            mapping=built.mapping,
        )
    for link in _links(record):
        item.add_link(link)

    _add_datacube(record, item)
    _add_table(record, item, item_built)
    _add_scientific(record, item)
    _add_version(record, item)
    return item


def _anchored(record: CDHRecord) -> pystac.Collection:
    """Hrefs assigned so ``to_dict`` emits links; unanchored they serialize null.

    Self-contained links are relative, so the root never reaches the output.
    """
    collection = build_collection(record)
    collection.normalize_hrefs(".")
    return collection


def build_collection(record: CDHRecord) -> pystac.Collection:
    """CDH record -> a Collection with its generated Items attached.

    Unanchored on purpose: hrefs set here resolve against the process
    directory, so a caller's ``save()`` would write there. Use
    ``normalize_and_save(dest)``.
    """
    collection = pystac.Collection(
        id=record.id,
        title=record.title or None,
        description=record.description,
        license=_license(record),
        extent=_extent(record),
        keywords=[keyword_term(k) for k in record.keywords] or None,
        providers=_providers(record) or None,
        catalog_type=pystac.CatalogType.SELF_CONTAINED,
    )
    _apply_cdh(collection, _collection_fields(record))
    if themes := build_themes(record):
        ThemesExtension.ext(collection, add_if_missing=True).apply(themes)

    contacts = build_contacts([c for c in record.contact if _needs_contact(c)])
    if contacts:
        ContactsExtension.ext(collection, add_if_missing=True).apply(contacts)

    summaries = _summaries(record)
    if summaries:
        collection.summaries = pystac.Summaries(
            {f"cgiar-cdh:{k}": v for k, v in summaries.items()}
        )

    collection_assets = _collection_assets(record)
    for built in collection_assets:
        collection.add_asset(built.key, built.asset)
        # on a Collection the extension places processing on the asset
        if isinstance(built.entry, DataAsset):
            _apply_processing(built.asset, processing_chain(record, built.entry))
        _apply_asset_extensions(
            record,
            collection,
            built.asset,
            built.entry,
            suffix=built.suffix,
            mapping=built.mapping,
        )

    for link in _links(record):
        collection.add_link(link)

    _add_datacube(record, collection)
    _add_table(record, collection, collection_assets)
    _add_scientific(record, collection)
    _add_version(record, collection)

    for item in _items(record):
        collection.add_item(item)

    return collection


def _license(record: CDHRecord) -> str:
    """The value for ``license``, warning when STAC will not read it as one.

    ``other`` is the spec's escape hatch and only says anything alongside a
    ``rel="license"`` link; ``proprietary`` was dropped in STAC 1.1.
    """
    value = record.license or "other"
    if value == "proprietary":
        warnings.warn(
            "license 'proprietary' was removed in STAC 1.1; using 'other'",
            stacklevel=2,
        )
        value = "other"
    if value == "other" and not any(
        link.rel == "license" for link in record.additional_links
    ):
        warnings.warn(
            f"record {record.id!r} has no SPDX license; STAC reads 'other' only "
            "alongside an additional_links entry with rel: license",
            stacklevel=2,
        )
    return value


# -- extent / providers / contacts ---------------------------------------
def _extent(record: CDHRecord) -> pystac.Extent:
    boxes = list(record.spatial.bbox) if record.spatial else []
    if not boxes:
        # STAC has no null form for a spatial extent, and a guess would match
        # every spatial search
        raise RecordError(
            f"record {record.id!r} has no spatial.bbox; a STAC Collection requires "
            "a spatial extent - use --schema ogc-records for non-spatial records"
        )
    if len(boxes) == 1:
        bbox = boxes
    else:
        bbox = [bbox_union(boxes), *boxes]
    return pystac.Extent(
        pystac.SpatialExtent(bbox),
        pystac.TemporalExtent([list(coverage(record))]),
    )


def _providers(record: CDHRecord) -> list[pystac.Provider]:
    """Contacts whose roles map onto the STAC provider enum, keyed by name.

    Roles outside the enum (point-of-contact, custodian) carry no provider
    meaning; those contacts reach STAC through the Contacts extension instead.
    """
    providers: dict[str, pystac.Provider] = {}
    for c in record.contact:
        roles = [pystac.ProviderRole(r) for r in c.roles if r in _PROVIDER_ROLES]
        name = c.organization or c.name
        if not roles or not name:
            continue
        existing = providers.get(name)
        if existing:
            existing.roles = sorted({*(existing.roles or []), *roles})
        else:
            providers[name] = pystac.Provider(name=name, roles=roles, url=c.url)
    return list(providers.values())


def _needs_contact(c: Any) -> bool:
    """Contacts carry what providers cannot: people, emails, unmapped roles."""
    return bool(c.email) or any(r not in _PROVIDER_ROLES for r in c.roles)


# -- collection-level fields ---------------------------------------------
def _name_url(entry: Any) -> dict[str, str] | None:
    """The extension's ``nameUrl``: a name, optionally a url, nothing else."""
    if entry is None:
        return None
    data = entry if isinstance(entry, dict) else entry.model_dump()
    name = data.get("name")
    return compact({"name": name, "url": data.get("url")}) if name else None


def _join_links(record: CDHRecord) -> list[dict[str, Any]]:
    """``joins[]`` -> a link to the joined record, carrying the key columns.

    ``target`` may be a bare id, which has no href; like a predecessor, that
    warns rather than becoming a link to nowhere. ``related`` is the rel
    because nothing registered describes a join.
    """
    links = []
    for join in record.joins:
        target, left = join.get("target"), join.get("left_fields")
        right = join.get("right_fields")
        if not (left and right):
            continue
        if not (target and str(target).startswith(("http://", "https://"))):
            warnings.warn(
                f"join target {target!r} is not a URL, so it cannot become a "
                "link and is dropped",
                stacklevel=2,
            )
            continue
        links.append(
            {
                "rel": "related",
                "href": target,
                "cgiar-cdh:left_fields": left,
                "cgiar-cdh:right_fields": right,
            }
        )
    return links


def _collection_fields(record: CDHRecord) -> dict[str, Any]:
    """CDH's own fields, unprefixed - :class:`CDHExtension` owns the namespace."""
    cdh, spatial = record.cdh, record.spatial
    usage = cdh.usage if cdh else None
    climate = record.climate or {}
    return compact(
        {
            "resource_type": record.resource_type,
            "domain": cdh.domain if cdh else None,
            "geography": spatial.geography if spatial else None,
            "series": _name_url(record.series),
            "funding": [u for f in record.funding if (u := _name_url(f))],
            "intended_uses": usage.intended_uses if usage else None,
            "not_recommended_for": usage.not_recommended_for if usage else None,
            "access": None if record.access == "public" else record.access,
            "access_note": record.access_note,
            "note": record.note,
            **{
                key: val
                for key in ("mip_era", "baseline", "bias_adjustment", "downscaling")
                # an all-empty dict carries no information
                if (val := climate.get(key))
                and (not isinstance(val, dict) or any(val.values()))
            },
            # only reporting units belong here; grid spacing is a cube step
            "spatial_resolution": [
                r
                for r in (spatial.resolution if spatial else [])
                if r.get("type") in ("point", "polygon")
            ],
        }
    )


def _summaries(record: CDHRecord) -> dict[str, Any]:
    climate = record.climate or {}
    return compact(
        {
            "scenarios": climate.get("scenarios"),
            "models": climate.get("models"),
        }
    )


def _add_scientific(record: CDHRecord, owner: pystac.Collection | pystac.Item) -> None:
    """DOI, citation and related works - the sci extension holds all three."""
    sci_doi, citation = doi(record), citation_string(record.citation)
    publications = [
        pub
        for p in record.related_publications
        if (
            pub := Publication(
                doi=p.get("doi"), citation=citation_string(p.get("citation")) or None
            )
        ).doi
        or pub.citation
    ]
    if not (sci_doi or citation or publications):
        return
    owner.ext.add("sci")
    owner.ext.sci.apply(
        doi=sci_doi, citation=citation or None, publications=publications or None
    )
    if publications:
        # pystac writes citation: null for a publication carrying only a doi,
        # and the schema wants a string or nothing
        fields = (
            owner.properties if isinstance(owner, pystac.Item) else owner.extra_fields
        )
        fields["sci:publications"] = [compact(p) for p in fields["sci:publications"]]


def _add_version(record: CDHRecord, owner: pystac.Collection | pystac.Item) -> None:
    """Version fields, and the extension that owns the predecessor link's rel."""
    if not (record.version or record.deprecated or predecessor_link(record)):
        return
    owner.ext.add("version")
    owner.ext.version.apply(version=record.version, deprecated=record.deprecated)


def _table_columns(record: CDHRecord) -> list[Column]:
    """``dimensions[]`` and ``variables[]`` as ``table:columns``.

    The same authored fields are cube axes for a gridded asset and columns for
    a tabular one - what differs is the asset, not the record. Only ``name`` is
    required, so an axis with no dtype is still a column, as Overture's are.
    """
    return [
        Column(
            compact(
                {
                    "name": name,
                    "description": field.get("description"),
                    "type": field.get("data_type"),
                }
            )
        )
        # keys first, then measures, as a table is usually laid out
        for field in (*record.dimensions, *record.variables)
        if (name := field.get("name"))
    ]


def _add_table(
    record: CDHRecord,
    owner: pystac.Collection | pystac.Item,
    built: list[_KeyedAsset],
) -> None:
    """Table fields, on the owner when every asset is one, else per asset.

    Columns describe the whole resource only when the whole resource is a
    table; alongside a Zarr or a COG they describe just that asset, which is
    also the only placement that stays true when the record mixes formats.
    ``table:row_count`` is omitted throughout: it needs the file.
    """
    data = [d for d in record.data if d.locations]
    tables = [d for d in data if is_table(d)]
    columns = _table_columns(record)
    if not (tables and columns):
        return
    geometry_column = record.spatial.geometry_column if record.spatial else None

    def apply(target: pystac.Collection | pystac.Item | pystac.Asset) -> None:
        TableExtension.ext(target, add_if_missing=True).columns = columns
        if geometry_column:
            TableExtension.ext(target).primary_geometry = geometry_column

    if len(tables) == len(data):
        apply(owner)
        return
    for keyed in built:
        if is_table(keyed.entry):
            apply(keyed.asset)


def _add_datacube(record: CDHRecord, owner: pystac.Collection | pystac.Item) -> None:
    dimensions = _cube_dimensions(record)
    variables = _cube_variables(record)
    if not (dimensions or variables):
        return
    owner.ext.add("cube")
    owner.ext.cube.apply(dimensions, variables or None)


# -- assets ---------------------------------------------------------------
def _require_unique(keyed: list[tuple[str, str]], what: str) -> None:
    """Reject duplicate keys, naming both sources.

    Keys are lowercased or slugged, so values the model sees as distinct can
    still collide here, and a collision silently drops a file.
    """
    seen: dict[str, str] = {}
    for key, source in keyed:
        if key in seen:
            raise RecordError(
                f"duplicate {what} {key!r}: produced by both {seen[key]} and "
                f"{source}; each must be unique"
            )
        seen[key] = source


def _collection_assets(record: CDHRecord) -> list[_KeyedAsset]:
    """``data[]`` entries that are not Items, plus ``additional_assets[]``.

    Rasters become Items when the record has an extent to give them
    (:func:`is_raster`); a non-spatial record has no Collection at all, so
    everything rides on its single Item instead.
    """
    assets: list[_KeyedAsset] = []
    keyed: list[tuple[str, str]] = []
    for i, d in enumerate(record.data):
        if not d.locations or (is_raster(d) and record.is_geospatial):
            continue
        for built in _store_assets(record, d, i):
            assets.append(built)
            keyed.append((built.key, f"data[{i}]"))

    for i, a in enumerate(record.additional_assets):
        if not a.locations:
            continue
        key = a.name or f"asset-{len(assets)}"
        assets.append(_KeyedAsset(key, _asset(a), a, {}, ""))
        keyed.append((key, f"additional_assets[{i}]"))

    _require_unique(keyed, "asset name")
    return assets


def _store_assets(record: CDHRecord, entry: DataAsset, i: int) -> list[_KeyedAsset]:
    """One store or table as Collection assets.

    A template here is Hive-style partitioning, so the canonical asset is the
    glob a reader prunes for itself - enumerating the files would restate what
    the layout already encodes. The files are listed after it anyway, for a
    client that just wants to open one.
    """
    name = entry.name or f"data-{i}"
    if not entry.href_template:
        return [_KeyedAsset(name, _asset(entry), entry, {}, "")]

    template = entry.href_template
    glob_suffix = re.sub(r"\{[^}]+\}", "*", template)
    glob = _asset(entry, glob_suffix)
    glob.title = f"{glob.title or name} (all partitions)"
    out = [_KeyedAsset(name, glob, entry, {}, glob_suffix)]
    for mapping in _expand(record, template):
        suffix = template.format(**mapping)
        asset = _asset(entry, suffix)
        values = "_".join(_asset_key(str(v)) for v in mapping.values())
        out.append(_KeyedAsset(f"{name}_{values}", asset, entry, mapping, suffix))
    return out


def _asset(entry: CDHAsset, suffix: str = "") -> pystac.Asset:
    """Build an asset, optionally expanding every location with a suffix.

    A suffix means the entry described a template, so its ``file_size`` is the
    whole set rather than this file - publishing it here would put the same
    wrong number on every expansion.
    """
    location = entry.locations[0]
    return pystac.Asset(
        href=location.url + suffix,
        title=location.title,
        description=entry.description,
        media_type=entry.media_type,
        roles=entry.roles or None,
        extra_fields=compact({"file:size": None if suffix else entry.file_size}),
    )


def _alternate(entry: CDHAsset, suffix: str = "") -> dict[str, dict[str, Any]]:
    """Locations beyond the first -> Alternate Assets."""
    if len(entry.locations) < 2:
        return {}
    keyed = [
        ((loc.title or f"alt-{i}").lower(), loc.url)
        for i, loc in enumerate(entry.locations[1:], start=1)
    ]
    _require_unique(keyed, f"alternate location key on asset {entry.name!r}")
    return {
        key: compact({"href": loc.url + suffix, "title": loc.title})
        for (key, _), loc in zip(keyed, entry.locations[1:], strict=True)
    }


def _apply_asset_extensions(
    record: CDHRecord,
    owner: pystac.Collection | pystac.Item,
    asset: pystac.Asset,
    entry: CDHAsset,
    *,
    suffix: str = "",
    mapping: dict[str, Any] | None = None,
) -> None:
    """Extension fields on an owned asset; pystac adds the URIs to the owner.

    Called after ``add_asset``: an asset extension declares itself on the
    asset's owner, so it needs one.
    """
    mapping = mapping or {}
    # token values pin this asset's position on the cube axes
    _apply_cdh(asset, {"partition": mapping})
    if alternate := _alternate(entry, suffix):
        AlternateAssetsExtension.ext(asset, add_if_missing=True).apply(alternate)

    size = asset.extra_fields.pop("file:size", None)
    if size is not None:
        asset.ext.add("file")
        asset.ext.file.apply(size=size)

    if record.spatial and record.spatial.crs:
        asset.ext.add("proj")
        asset.ext.proj.apply(code=str(record.spatial.crs).strip())

    data_entry = entry if isinstance(entry, DataAsset) else None
    bands = _bands(record, data_entry, selected_variable=mapping.get("variable"))
    if bands:
        asset.ext.add("raster")
        asset.ext.raster.apply(bands=bands)
        if any("classification:classes" in b.properties for b in bands):
            owner.ext.add("classification")


# numpy spellings the Raster extension gives a different name
_DTYPE_ALIASES = {"complex64": "cfloat32", "complex128": "cfloat64"}


def _data_type(value: Any) -> DataType | None:
    """CDH numpy-style dtype -> Raster ``data_type``.

    The Raster enum is numeric-only, so other dtypes degrade to ``other``.
    """
    if not value:
        return None
    name = str(value).strip().lower()
    try:
        return DataType(_DTYPE_ALIASES.get(name, name))
    except ValueError:
        warnings.warn(
            f"data_type {value!r} is not a Raster extension type; using 'other'",
            stacklevel=2,
        )
        return DataType.OTHER


def _bands(
    record: CDHRecord,
    entry: DataAsset | None,
    *,
    selected_variable: Any | None = None,
) -> list[RasterBand]:
    """Applicable variables -> ``raster:bands``, for array assets of any format.

    Carries what ``cube:variables`` cannot: ``data_type``, per-asset
    ``nodata``, and classes (the only placement the Classification extension
    validates - ROADMAP 6b). A band left with only name/unit is dropped.
    """
    if entry is None:
        return []
    variables = record.variables
    if selected_variable is not None:
        variables = [v for v in variables if v.get("name") == selected_variable]

    classes = _classes_by_variable(record)
    bands = []
    for v in variables:
        name = v.get("name")
        # a variable states its own no-data; the entry's covers the whole set
        raw = v.get("nodata", entry.nodata)
        band = RasterBand.create(
            data_type=_data_type(v.get("data_type")),
            unit=v.get("unit"),
            nodata=NoDataStrings(raw) if isinstance(raw, str) else raw,
            spatial_resolution=_metre_resolution(record),
        )
        if name:
            band.properties["name"] = name
            if name in classes:
                ClassificationExtension.ext(band).apply(classes=classes[name])
        bands.append(band)
    # name and unit alone would only restate cube:variables
    if not any(b.properties.keys() - {"name", "unit"} for b in bands):
        return []
    return bands


# -- items ----------------------------------------------------------------
def _items(record: CDHRecord) -> list[pystac.Item]:
    """One Item per temporal position, carrying that position's files as assets.

    Cube axes become asset keys, not Items: the raster loaders select by asset
    key and silently fuse Items sharing a footprint and timestamp. Time is the
    exception, being the axis STAC search is built on, so a template that names
    a temporal dimension splits there. See ROADMAP 9.
    """
    rasters = _item_data(record)
    if not rasters:
        return []

    temporal = _temporal_tokens(record)
    groups: dict[tuple[Any, ...], list[_KeyedAsset]] = {}
    for item_asset in _item_assets(record):
        when = tuple(v for t, v in item_asset.mapping.items() if t in temporal)
        groups.setdefault(when, []).append(item_asset)
    if any(len(when) > 1 for when in groups):
        raise RecordError(
            f"record {record.id!r} templates on more than one temporal dimension; "
            "an Item takes a single position in time"
        )

    bbox = first_bbox(record)
    items = []
    for when, members in groups.items():
        instant, start, end = _item_time(record, *when)
        # "data" keeps the id of an untimed record's single Item unchanged
        position = "-".join(_asset_key(str(v)) for v in when) or "data"
        item = pystac.Item(
            id=f"{record.id}-{position}",
            geometry=geometry(record),
            bbox=bbox,
            datetime=instant,
            start_datetime=start,
            end_datetime=end,
            properties={},
        )
        _apply_cdh(item, _item_properties(record, members))
        if sci_doi := doi(record):
            item.ext.add("sci")
            item.ext.sci.apply(doi=sci_doi)
        # the extension requires processing fields in an Item's properties
        _apply_processing(item, processing_chain(record, *rasters))
        _require_unique([(m.key, str(m.mapping)) for m in members], "asset key")
        for member in members:
            item.add_asset(member.key, member.asset)
            _apply_asset_extensions(
                record,
                item,
                member.asset,
                member.entry,
                suffix=member.suffix,
                mapping=member.mapping,
            )
        for link in processing_links(record, *rasters):
            item.add_link(pystac.Link.from_dict(link))
        items.append(item)
    return items


def _item_properties(record: CDHRecord, members: list[_KeyedAsset]) -> dict[str, Any]:
    """This Item's axis coverage, plus the record facets worth filtering on.

    Item properties are what a stac-geoparquet mirror turns into top-level
    columns, so a field left on the Collection cannot be queried. Coverage is
    listed rather than split into an Item per crop, which would fuse in the
    raster loaders (ROADMAP 9).
    """
    coverage: dict[str, set[str]] = {}
    for member in members:
        for axis, value in member.mapping.items():
            coverage.setdefault(axis, set()).add(str(value))
    return compact(
        {
            "partition": {axis: sorted(v) for axis, v in coverage.items()},
            "domain": record.cdh.domain if record.cdh else None,
            "resource_type": record.resource_type,
        }
    )


def _item_data(record: CDHRecord) -> list[DataAsset]:
    """``data[]`` entries that become Items."""
    return [d for d in record.data if d.locations and is_raster(d)]


def template_tokens(template: str) -> list[str]:
    """The ``{name}`` placeholders in a template, in order.

    Formatter, not a regex: it parses what ``.format()`` will.
    """
    return [f for _, f, _, _ in string.Formatter().parse(template) if f]


def _expand(record: CDHRecord, template: str) -> list[dict[str, Any]]:
    """Every token combination a template expands to."""
    tokens = template_tokens(template)
    axes = [_token_values(record, t) for t in tokens]
    return [dict(zip(tokens, combo, strict=True)) for combo in itertools.product(*axes)]


def _temporal_tokens(record: CDHRecord) -> set[str]:
    """Dimension names that split into Items rather than into asset keys."""
    return {
        d["name"]
        for d in record.dimensions
        if d.get("type") == "temporal" and d.get("name")
    }


class _KeyedAsset(NamedTuple):
    """One built asset and what it was built from.

    ``suffix`` has to travel with it: alternate locations are expanded from the
    same template, so an asset that dropped it would mirror the wrong file.
    """

    key: str
    asset: pystac.Asset
    entry: CDHAsset
    #: token values, pinning this file's position on every axis
    mapping: dict[str, Any]
    suffix: str


def _item_time(
    record: CDHRecord, position: Any = None
) -> tuple[datetime | None, datetime | None, datetime | None]:
    """``(datetime, start, end)`` for a generated Item.

    ``position`` is the Item's own value on the temporal axis when the template
    splits there; otherwise the record's date or interval covers it. ``temporal``
    is optional in CDH but an Item must carry a time, so a record with raster
    data and neither cannot be encoded.
    """
    date = position or (record.temporal.date if record.temporal else None)
    if date:
        start = to_datetime(date, end=False)
        end = to_datetime(date, end=True)
        if start == end:
            return start, None, None
        # a reduced-precision date spans a period, so carry the range; datetime
        # stays populated because that is what clients search on
        return start, start, end
    start, end = coverage(record)
    if start and end:
        return None, start, end
    raise RecordError(
        f"record {record.id!r} has raster data but no temporal date or "
        "interval; a STAC Item requires one"
    )


def _item_assets(record: CDHRecord) -> list[_KeyedAsset]:
    """Every raster file, keyed within the Item it belongs to."""
    temporal = _temporal_tokens(record)
    entries = _item_data(record)
    # peers share the axis values, so every one of them is named, not just the
    # ones after the first
    named = sum(1 for d in entries if d.href_template) > 1
    out = []
    for i, entry in enumerate(entries):
        if not entry.href_template:
            key = _asset_key(entry.name or f"data-{i}")
            out.append(_KeyedAsset(key, _asset(entry), entry, {}, ""))
            continue
        template = entry.href_template
        for mapping in _expand(record, template):
            # temporal values name the Item, so only cube axes key the asset
            axes = [str(v) for t, v in mapping.items() if t not in temporal]
            parts = [entry.name or f"data-{i}", *axes] if named or not axes else axes
            # slugged to work as an xarray variable name
            key = "_".join(_asset_key(p) for p in parts)
            suffix = template.format(**mapping)
            asset = _asset(entry, suffix)
            out.append(_KeyedAsset(key, asset, entry, mapping, suffix))
    return out


def _token_values(record: CDHRecord, token: str) -> list[Any]:
    if token == "variable":  # reserved token: expands over variable names
        values = [v.get("name") for v in record.variables if v.get("name")]
    else:
        dim = next((d for d in record.dimensions if d.get("name") == token), None)
        values = dim.get("values", []) if dim else []
    if not values:
        # an unresolved token expands to nothing, silently emitting no assets
        raise RecordError(
            f"href_template token {{{token}}} matches no dimension or variable"
        )
    return values


# -- processing -----------------------------------------------------------
def _apply_processing(
    obj: pystac.Asset | pystac.Item, chain: list[dict[str, Any]]
) -> None:
    """One asset's step chain -> Processing Extension fields."""
    lineage = "\n".join(
        f"{s['id']}: {s['description']}" for s in chain if s.get("description")
    )
    dates = [to_rfc3339(s["date"]) for s in chain if s.get("date")]
    software = {}
    for step in chain:
        code = step.get("code") or {}
        if code.get("url") and code.get("version"):
            name = code["url"].rstrip("/").rsplit("/", 1)[-1]
            software[name] = code["version"]
    if not (lineage or dates or software):
        return
    ProcessingExtension.ext(obj, add_if_missing=True).apply(
        lineage=lineage or None,
        datetime=dates[-1] if dates else None,
        software=software or None,
    )


def _links(record: CDHRecord) -> list[pystac.Link]:
    links: list[dict[str, Any]] = []
    if cite := doi(record):
        links.append({"rel": "cite-as", "href": doi_url(cite)})
    if predecessor := predecessor_link(record):
        links.append(predecessor)
    for link in record.additional_links:
        if link.url:
            links.append(
                {"rel": link.rel or "related", "href": link.url, "title": link.name}
            )
    links.extend(_join_links(record))
    links.extend(describedby_links(record))
    links.extend(processing_links(record))
    return [pystac.Link.from_dict(link) for link in links]


# -- datacube -------------------------------------------------------------
#: A cube extent is the record's WGS84 bbox, so only a step in the same units
#: describes it. Metres belong on the raster band instead.
DEGREE_UNITS = frozenset({"degree", "degrees", "deg"})
METRE_UNITS = frozenset({"m", "metre", "metres", "meter", "meters"})


def _grid_steps(record: CDHRecord) -> dict[str, float]:
    """Grid spacing per axis in degrees, from ``spatial.resolution``.

    ``xy`` is shorthand for the same spacing on both axes; ``x`` and ``y`` say
    them separately when they differ.
    """
    steps: dict[str, float] = {}
    for entry in record.spatial.resolution if record.spatial else []:
        value = entry.get("value")
        if value is None or str(entry.get("unit", "")).lower() not in DEGREE_UNITS:
            continue
        if entry.get("type") == "xy":
            steps["x"] = steps["y"] = float(value)
        elif entry.get("type") in ("x", "y"):
            steps[str(entry["type"])] = float(value)
    return steps


def _metre_resolution(record: CDHRecord) -> float | None:
    """Grid spacing in metres, the only unit ``raster:bands`` takes."""
    for entry in record.spatial.resolution if record.spatial else []:
        if (
            entry.get("type") in ("xy", "x")
            and entry.get("value") is not None
            and str(entry.get("unit", "")).lower() in METRE_UNITS
        ):
            return float(entry["value"])
    return None


def _reference_system(crs: str | None) -> int | str | None:
    """Datacube takes an EPSG code as an integer, anything else as WKT2."""
    code = (crs or "").strip()
    if code.upper().startswith("EPSG:") and code[5:].isdigit():
        return int(code[5:])
    return code or None


def _spatial_dimensions(record: CDHRecord) -> dict[str, Dimension]:
    """``x``/``y`` cube axes, derived from the extent and the grid spacing.

    The grid belongs here rather than in ``cgiar-cdh:spatial_resolution``,
    which carries only point and polygon reporting units. ``step`` is positive
    on both axes: ``extent`` is ``[min, max]``, so it is the space between
    successive values, not a north-up geotransform's signed pixel size.
    """
    steps = _grid_steps(record)
    bbox = first_bbox(record)
    if not (steps and bbox):
        return {}
    west, south, east, north = (
        (bbox[0], bbox[1], bbox[3], bbox[4]) if len(bbox) == 6 else bbox
    )
    crs = _reference_system(record.spatial.crs if record.spatial else None)
    extents = {"x": [west, east], "y": [south, north]}
    return {
        axis: Dimension.from_dict(
            compact(
                {
                    "type": "spatial",
                    "axis": axis,
                    "extent": extents[axis],
                    "step": step,
                    "reference_system": crs,
                }
            )
        )
        for axis, step in steps.items()
        if axis in extents
    }


def _cube_dimensions(record: CDHRecord) -> dict[str, Dimension]:
    """CDH ``dimensions[]`` -> ``cube:dimensions``.

    Temporal values are normalized to strings and give their dimension's
    extent. ``step`` remains the authored cadence.
    """
    # authored axes win: a record that states its own x/y is not second-guessed
    dims = _spatial_dimensions(record)
    for d in record.dimensions:
        name = d.get("name")
        if not name:
            continue
        dim_type, axis = d.get("type"), None
        # the standard serializes a vertical axis as datacube's spatial/z, not
        # as a type of its own - datacube has no "z" type
        if dim_type == "z":
            dim_type, axis = "spatial", "z"
        values = d.get("values")
        if dim_type == "temporal" and values:
            values = [str(value) for value in values]
        dims[name] = Dimension.from_dict(
            compact(
                {
                    "type": dim_type,
                    "axis": axis,
                    "description": d.get("description"),
                    "extent": _temporal_extent(record, values or [])
                    if dim_type == "temporal"
                    else None,
                    "values": values,
                    "unit": d.get("unit"),
                    "reference_system": d.get("reference_system"),
                    "step": d.get("step"),
                }
            )
        )
    return dims


def _temporal_extent(record: CDHRecord, values: list[str]) -> list[str | None]:
    """Bounds across the axis values, or the record's coverage when unlisted.

    A temporal axis need not enumerate its steps (daily data over a decade
    would not), and datacube reads a dimension without an extent as untyped.
    """
    starts = [d for value in values if (d := to_datetime(value))]
    ends = [d for value in values if (d := to_datetime(value, end=True))]
    if starts and ends:
        return [datetime_to_str(min(starts)), datetime_to_str(max(ends))]
    return [datetime_to_str(value) if value else None for value in coverage(record)]


def _cube_variables(record: CDHRecord) -> dict[str, Variable]:
    """CDH ``variables[]`` -> ``cube:variables``.

    Physical and classification metadata rides on ``raster:bands`` instead.
    """
    # the standard reads an omitted dimensions as "spans all of them", which
    # includes the x/y axes derived from the grid
    every = list(_cube_dimensions(record))
    variables = {}
    for v in record.variables:
        name = v.get("name")
        if not name:
            continue
        variables[name] = Variable.from_dict(
            {
                "type": "data",
                "dimensions": v.get("dimensions") or every,
                **compact(
                    {
                        "description": v.get("description"),
                        "unit": v.get("unit"),
                    }
                ),
            }
        )
    return variables


def _asset_key(value: str) -> str:
    """STAC puts no pattern on asset keys, so keep the text and drop only what
    would be awkward as an xarray variable name."""
    return re.sub(r"[^\w-]+", "_", value).strip("_")


def _class_name(label: str) -> str:
    """Classification requires ``^[0-9A-Za-z-_]+$``, so transliterate rather
    than drop the characters it cannot take; ``title`` keeps the original."""
    ascii_only = unicodedata.normalize("NFKD", label).encode("ascii", "ignore").decode()
    return re.sub(r"[^0-9A-Za-z_-]+", "_", ascii_only).strip("_")


def _classes_by_variable(record: CDHRecord) -> dict[str, list[Classification]]:
    """CDH ``classes[]`` -> Classification Class Objects, keyed by variable."""
    out: dict[str, list[Classification]] = {}
    for entry in record.classes:
        variable = entry.get("variable")
        if not variable:
            continue
        objs = []
        for c in entry.get("values", []):
            value, label = c.get("value"), c.get("label")
            if type(value) is not int:  # bool is an int subclass; JSON says no
                warnings.warn(
                    f"variable {variable!r}: classification class {label or value!r} "
                    f"has non-integer value {value!r}; dropped",
                    stacklevel=2,
                )
                continue
            objs.append(
                Classification.create(
                    value=value,
                    name=_class_name(label or "") or str(value),
                    title=label,
                    description=c.get("description"),
                )
            )
        if objs:
            out[variable] = objs
    return out
