"""STAC output schema.

Per ``spec/mapping-stac.md`` §4.5, a CDH record serializes to a STAC
**Collection** (not a bare Item). Items are generated only for ``data[]``
entries carrying an ``href_template`` (§5.2): one Item per token combination.
A ``data[]`` entry without a template is just a Collection-level asset.

Implemented: core Collection fields, extent, providers, themes, datacube
(``cube:dimensions``/``cube:variables`` with temporal ``step``), climate,
summaries (scenarios/models), assets + alternate locations, Raster Extension
``raster:bands`` (carrying variable ``data_type`` and ``nodata``) on raster
assets, and href_template Item expansion.

TODO(crosswalk): spatial.resolution -> cube step on the spatial grid; Table
extension for tabular data; Classification; Projection; processing lineage.
"""

from __future__ import annotations

import itertools
import re
from typing import Any

from cdh_metadata_tools.model import CDHRecord
from cdh_metadata_tools.schemas.base import (
    BaseOutputSchema,
    bbox_to_polygon,
    build_themes,
    first_bbox,
    to_rfc3339,
)

STAC_VERSION = "1.0.0"

EXT = {
    "scientific": "https://stac-extensions.github.io/scientific/v1.0.0/schema.json",
    "datacube": "https://stac-extensions.github.io/datacube/v2.3.0/schema.json",
    "classification": "https://stac-extensions.github.io/classification/v1.1.0/schema.json",
    "themes": "https://stac-extensions.github.io/themes/v1.0.0/schema.json",
    "version": "https://stac-extensions.github.io/version/v1.2.0/schema.json",
    "raster": "https://stac-extensions.github.io/raster/v1.1.0/schema.json",
    "projection": "https://stac-extensions.github.io/projection/v2.0.0/schema.json",
    "processing": "https://stac-extensions.github.io/processing/v1.2.0/schema.json",
    "alternate": "https://stac-extensions.github.io/alternate-assets/v1.2.0/schema.json",
    "file": "https://stac-extensions.github.io/file/v2.1.0/schema.json",
}

_TOKEN = re.compile(r"{(\w+)}")


def _is_raster(media_type: str | None) -> bool:
    return bool(media_type) and "tiff" in media_type.lower()


class STACOutputSchema(BaseOutputSchema):
    name = "stac"
    description = "SpatioTemporal Asset Catalog (STAC) Collection"
    outputformat = "json"

    def encode(self, record: CDHRecord) -> dict[str, Any]:
        collection: dict[str, Any] = {
            "type": "Collection",
            "stac_version": STAC_VERSION,
            "stac_extensions": self._extensions(record),
            "id": record.id,
            "title": record.title,
            "description": record.description,
            "license": record.license,
            "extent": self._extent(record),
            "links": self._links(record),
            "assets": self._assets(record),
        }
        if record.keywords:
            collection["keywords"] = [_keyword_term(k) for k in record.keywords]

        providers = _providers(record)
        if providers:
            collection["providers"] = providers

        summaries = self._summaries(record)
        if summaries:
            collection["summaries"] = summaries

        collection.update(self._collection_fields(record))
        return collection

    def encode_items(self, record: CDHRecord) -> list[dict[str, Any]]:
        """Items produced from ``data[]`` entries with an ``href_template``."""
        items: list[dict[str, Any]] = []
        bbox = first_bbox(record)
        geometry = bbox_to_polygon(bbox) if bbox else None
        datetime_props = _temporal(record)
        for entry in record.data:
            if not entry.href_template or not entry.locations:
                continue
            tokens = _TOKEN.findall(entry.href_template)
            axes = [self._token_values(record, t) for t in tokens]
            base = entry.locations[0].url or ""
            for combo in itertools.product(*axes):
                mapping = dict(zip(tokens, combo, strict=False))
                href = base + entry.href_template.format(**mapping)
                slug = "-".join(str(v) for v in combo)
                props: dict[str, Any] = {**datetime_props}
                for tok, val in mapping.items():
                    # token values pin the Item's position on the cube axes
                    props[tok if tok != "variable" else "cgiar-cdh:variable"] = val
                asset: dict[str, Any] = {"href": href, "roles": ["data"]}
                if entry.media_type:
                    asset["type"] = entry.media_type
                bands = _raster_bands(record, entry)
                if bands and _is_raster(entry.media_type):
                    asset["raster:bands"] = bands
                proj = _projection(record)
                if proj:
                    asset.update(proj)
                items.append(
                    {
                        "type": "Feature",
                        "stac_version": STAC_VERSION,
                        "stac_extensions": self._extensions(record),
                        "id": f"{record.id}-{slug}",
                        "collection": record.id,
                        "geometry": geometry,
                        "bbox": bbox,
                        "properties": props,
                        "assets": {entry.name or "data": asset},
                        "links": [],
                    }
                )
        return items

    def _token_values(self, record: CDHRecord, token: str) -> list[Any]:
        if token == "variable":  # reserved token: expands over variable names
            return [v.get("name") for v in record.variables if v.get("name")]
        dim = next((d for d in record.dimensions if d.get("name") == token), None)
        return dim.get("values", []) if dim else []

    # -- extent / summaries ----------------------------------------------
    def _extent(self, record: CDHRecord) -> dict[str, Any]:
        bbox = first_bbox(record) or [-180, -90, 180, 90]
        interval = _temporal_interval(record)
        return {
            "spatial": {"bbox": [bbox]},
            "temporal": {"interval": [interval]},
        }

    def _summaries(self, record: CDHRecord) -> dict[str, Any]:
        summaries: dict[str, Any] = {}
        c = record.climate or {}
        if c.get("scenarios"):
            summaries["cgiar-cdh:scenarios"] = c["scenarios"]
        if c.get("models"):
            summaries["cgiar-cdh:models"] = c["models"]
        return summaries

    # -- collection-level extension fields -------------------------------
    def _collection_fields(self, record: CDHRecord) -> dict[str, Any]:
        out: dict[str, Any] = {}

        if record.citation:
            out["sci:citation"] = _citation_string(record)
        doi = _doi(record)
        if doi:
            out["sci:doi"] = doi

        if record.resource_type:
            out["cgiar-cdh:resource_type"] = record.resource_type
        if record.cdh and record.cdh.domain:
            out["cgiar-cdh:domain"] = record.cdh.domain
        if record.cdh and record.cdh.not_recommended_for:
            out["cgiar-cdh:not_recommended_for"] = record.cdh.not_recommended_for
        if record.access and record.access != "public":
            out["cgiar-cdh:access"] = record.access
        if record.access_note:
            out["cgiar-cdh:access_note"] = record.access_note
        if record.note:
            out["cgiar-cdh:note"] = record.note
        if record.version:
            out["version"] = record.version

        # climate collection-level fields
        c = record.climate or {}
        for key in ("mip_era", "baseline", "bias_adjustment", "downscaling"):
            val = c.get(key)
            if val and (not isinstance(val, dict) or any(val.values())):
                out[f"cgiar-cdh:{key}"] = val

        # full spatial resolution list (grid step derivation is a TODO)
        if record.spatial and record.spatial.resolution:
            out["cgiar-cdh:spatial_resolution"] = record.spatial.resolution

        # processing lineage (source step -> Collection-level fields)
        out.update(_processing_collection(record))

        themes = build_themes(record)
        if themes:
            out["themes"] = themes

        dims = _cube_dimensions(record)
        if dims:
            out["cube:dimensions"] = dims
        variables = _cube_variables(record)
        if variables:
            out["cube:variables"] = variables

        return out

    def _extensions(self, record: CDHRecord) -> list[str]:
        exts: list[str] = []
        if record.citation or _doi(record):
            exts.append(EXT["scientific"])
        if record.version:
            exts.append(EXT["version"])
        if record.dimensions or record.variables:
            exts.append(EXT["datacube"])
        if record.classes:
            exts.append(EXT["classification"])
        if record.spatial and record.spatial.crs:
            exts.append(EXT["projection"])
        if record.processing:
            exts.append(EXT["processing"])
        if build_themes(record):
            exts.append(EXT["themes"])
        if any(_is_raster(d.media_type) for d in record.data) and record.variables:
            exts.append(EXT["raster"])
        if any(len(d.locations) > 1 for d in record.data):
            exts.append(EXT["alternate"])
        if any(d.file_size for d in record.data):
            exts.append(EXT["file"])
        return exts

    # -- assets & links --------------------------------------------------
    def _assets(self, record: CDHRecord) -> dict[str, Any]:
        assets: dict[str, Any] = {}
        for i, d in enumerate(record.data):
            if d.href_template:
                continue  # templated entries become Items, not Collection assets
            if not d.locations:
                continue
            assets[d.name or f"data-{i}"] = self._asset(record, d)
        for a in record.additional_assets:
            locations = a.get("locations") or []
            if not locations:
                continue
            key = a.get("name") or f"asset-{len(assets)}"
            asset: dict[str, Any] = {"href": locations[0].get("url")}
            if a.get("description"):
                asset["description"] = a["description"]
            if a.get("media_type"):
                asset["type"] = a["media_type"]
            if a.get("roles"):
                asset["roles"] = a["roles"]
            size = _file_size_bytes(a.get("file_size"))
            if size is not None:
                asset["file:size"] = size
            assets[key] = asset
        return assets

    def _asset(self, record: CDHRecord, d: Any) -> dict[str, Any]:
        asset: dict[str, Any] = {"href": d.locations[0].url, "roles": ["data"]}
        if d.locations[0].title:
            asset["title"] = d.locations[0].title
        if d.description:
            asset["description"] = d.description
        if d.media_type:
            asset["type"] = d.media_type
        size = _file_size_bytes(d.file_size)
        if size is not None:
            asset["file:size"] = size
        # extra locations -> Alternate Assets
        if len(d.locations) > 1:
            alternate: dict[str, Any] = {}
            for j, loc in enumerate(d.locations[1:], start=1):
                akey = (loc.title or f"alt-{j}").lower()
                alternate[akey] = {"href": loc.url}
                if loc.title:
                    alternate[akey]["title"] = loc.title
            asset["alternate"] = alternate
        bands = _raster_bands(record, d)
        if bands and _is_raster(d.media_type):
            asset["raster:bands"] = bands
        proj = _projection(record)
        if proj:
            asset.update(proj)
        # asset-level processing from non-source steps this asset references
        asset.update(_asset_processing(record, d))
        return asset

    def _links(self, record: CDHRecord) -> list[dict[str, Any]]:
        links: list[dict[str, Any]] = []
        doi = _doi(record)
        if doi:
            links.append({"rel": "cite-as", "href": _doi_url(doi)})
        if record.previous_version:
            links.append(
                {"rel": "predecessor-version", "href": record.previous_version}
            )
        for link in record.additional_links:
            if link.url:
                entry = {"rel": link.rel or "related", "href": link.url}
                if link.name:
                    entry["title"] = link.name
                links.append(entry)
        links.extend(_describedby_links(record))
        links.extend(_processing_links(record))
        return links


# --- shared helpers (also reused by the OGC Records encoder) -------------
def _keyword_term(kw: Any) -> str:
    if isinstance(kw, dict):
        return kw.get("term", "")
    return str(kw)


def _temporal(record: CDHRecord) -> dict[str, Any]:
    t = record.temporal
    if not t:
        return {"datetime": None}
    if t.date:
        return {"datetime": to_rfc3339(t.date)}
    if t.start_date or t.end_date:
        return {
            "datetime": None,
            "start_datetime": to_rfc3339(t.start_date),
            "end_datetime": to_rfc3339(t.end_date, end=True),
        }
    return {"datetime": None}


def _temporal_interval(record: CDHRecord) -> list[Any]:
    t = record.temporal
    if not t:
        return [None, None]
    if t.date:
        return [to_rfc3339(t.date), to_rfc3339(t.date, end=True)]
    return [to_rfc3339(t.start_date), to_rfc3339(t.end_date, end=True)]


def _providers(record: CDHRecord) -> list[dict[str, Any]]:
    providers = []
    for c in record.contact:
        name = c.organization or c.name
        if not name:
            continue
        p: dict[str, Any] = {"name": name}
        if c.roles:
            p["roles"] = c.roles
        if c.url:
            p["url"] = c.url
        providers.append(p)
    return providers


def _citation_string(record: CDHRecord) -> str:
    c = record.citation
    if not c:
        return ""
    parts = []
    if c.authors:
        parts.append(", ".join(c.authors))
    if c.date:
        parts.append(f"({c.date})")
    if c.title:
        parts.append(c.title)
    if c.publisher:
        parts.append(c.publisher)
    return ". ".join(parts)


def _doi(record: CDHRecord) -> str | None:
    if record.doi:
        return record.doi
    if record.citation and record.citation.doi:
        return record.citation.doi
    return None


def _doi_url(doi: str) -> str:
    return doi if doi.startswith("http") else f"https://doi.org/{doi}"


def _describedby_links(record: CDHRecord) -> list[dict[str, Any]]:
    """Emit ``rel=describedby`` links for sidecar assets.

    Long class lists (and other describing sidecars) are carried as
    ``additional_assets`` with ``describedby`` in their roles; each yields a
    ``rel=describedby`` link so the description is followable. This is also how
    the OGC Records encoding surfaces ``classes[]`` (crosswalk).
    """
    links: list[dict[str, Any]] = []
    for a in record.additional_assets:
        roles = a.get("roles") or []
        if "describedby" not in roles:
            continue
        locations = a.get("locations") or []
        if not locations or not locations[0].get("url"):
            continue
        entry: dict[str, Any] = {"rel": "describedby", "href": locations[0]["url"]}
        if a.get("media_type"):
            entry["type"] = a["media_type"]
        if a.get("name"):
            entry["title"] = a["name"]
        links.append(entry)
    return links


def _cube_dimensions(record: CDHRecord) -> dict[str, Any]:
    """CDH ``dimensions[]`` -> Datacube ``cube:dimensions`` (keyed by name).

    ``values`` is a discrete list (CDH does not use ``extent``). ``step`` (an
    ISO 8601 duration) is only valid on ``type: temporal`` dimensions.
    """
    dims: dict[str, Any] = {}
    for d in record.dimensions:
        name = d.get("name")
        if not name:
            continue
        entry: dict[str, Any] = {}
        if d.get("type"):
            entry["type"] = d["type"]
        if d.get("description"):
            entry["description"] = d["description"]
        if d.get("values"):
            entry["values"] = d["values"]
        if d.get("reference_system"):
            entry["reference_system"] = d["reference_system"]
        if d.get("step"):
            entry["step"] = d["step"]
        dims[name] = entry
    return dims


def _cube_variables(record: CDHRecord) -> dict[str, Any]:
    """CDH ``variables[]`` -> Datacube ``cube:variables`` (keyed by name).

    Note: ``data_type`` is NOT a Datacube variable field; it is carried on the
    Raster Extension ``raster:bands`` instead (see :func:`_raster_bands`).
    Classified variables carry ``classification:classes`` (Classification
    Extension), attached to the relevant variable per mapping-stac §4.4.
    """
    classes_by_var = _classes_by_variable(record)
    variables: dict[str, Any] = {}
    for v in record.variables:
        name = v.get("name")
        if not name:
            continue
        entry: dict[str, Any] = {"type": "data"}
        entry["dimensions"] = v.get("dimensions", [])
        if v.get("description"):
            entry["description"] = v["description"]
        if v.get("unit"):
            entry["unit"] = v["unit"]
        if name in classes_by_var:
            entry["classification:classes"] = classes_by_var[name]
        variables[name] = entry
    return variables


def _classes_by_variable(record: CDHRecord) -> dict[str, list[dict[str, Any]]]:
    """CDH ``classes[]`` -> ``{variable: [Class Object, ...]}``.

    Each Class Object is ``{value, title, description}`` (CDH ``label`` maps to
    the STAC Classification ``title``).
    """
    out: dict[str, list[dict[str, Any]]] = {}
    for entry in record.classes:
        var = entry.get("variable")
        if not var:
            continue
        objs: list[dict[str, Any]] = []
        for c in entry.get("values", []):
            obj: dict[str, Any] = {}
            if c.get("value") is not None:
                obj["value"] = c["value"]
            if c.get("label"):
                obj["title"] = c["label"]
            if c.get("description"):
                obj["description"] = c["description"]
            if obj:
                objs.append(obj)
        if objs:
            out[var] = objs
    return out


def _projection(record: CDHRecord) -> dict[str, Any]:
    """CDH ``spatial.crs`` -> Projection Extension ``proj:code`` (preferred)."""
    if not (record.spatial and record.spatial.crs):
        return {}
    return {"proj:code": str(record.spatial.crs).strip()}


def _source_step(record: CDHRecord) -> dict[str, Any] | None:
    for step in record.processing:
        if step.get("id") == "source":
            return step
    return None


def _processing_collection(record: CDHRecord) -> dict[str, Any]:
    """Source step -> Collection-level Processing Extension fields."""
    step = _source_step(record)
    if not step:
        return {}
    out: dict[str, Any] = {}
    if step.get("description"):
        out["processing:lineage"] = step["description"]
    if step.get("date"):
        out["processing:datetime"] = to_rfc3339(step["date"])
    software = _software(step)
    if software:
        out["processing:software"] = software
    return out


def _software(step: dict[str, Any]) -> dict[str, Any]:
    """``{ <code.url basename>: code.version }`` for ``processing:software``."""
    code = step.get("code") or {}
    url, version = code.get("url"), code.get("version")
    if not url or not version:
        return {}
    name = url.rstrip("/").rsplit("/", 1)[-1] or url
    return {name: version}


def _processing_links(record: CDHRecord) -> list[dict[str, Any]]:
    """code.url -> rel=processing-expression; derived_from -> rel=derived_from."""
    links: list[dict[str, Any]] = []
    for step in record.processing:
        code = step.get("code") or {}
        if code.get("url"):
            link: dict[str, Any] = {
                "rel": "processing-expression",
                "href": code["url"],
            }
            if code.get("version"):
                link["cgiar-cdh:code_version"] = code["version"]
            links.append(link)
    source = _source_step(record)
    if source:
        for d in source.get("derived_from", []):
            if d.get("url"):
                entry: dict[str, Any] = {"rel": "derived_from", "href": d["url"]}
                if d.get("title"):
                    entry["title"] = d["title"]
                links.append(entry)
    return links


def _asset_processing(record: CDHRecord, entry: Any) -> dict[str, Any]:
    """Non-source steps referenced by an asset -> asset-level processing fields."""
    step_ids = getattr(entry, "processing_steps", None) or []
    steps = [
        s
        for s in record.processing
        if s.get("id") in step_ids and s.get("id") != "source"
    ]
    if not steps:
        return {}
    last = steps[-1]
    out: dict[str, Any] = {}
    if last.get("description"):
        out["processing:lineage"] = last["description"]
    if last.get("date"):
        out["processing:datetime"] = to_rfc3339(last["date"])
    return out


def _raster_bands(record: CDHRecord, entry: Any) -> list[dict[str, Any]]:
    """Variables -> Raster Extension ``raster:bands`` for a raster asset.

    ``data_type`` (numpy-style) and the asset's ``nodata`` are native
    ``raster:bands`` fields.
    """
    bands: list[dict[str, Any]] = []
    nodata = getattr(entry, "nodata", None)
    for v in record.variables:
        band: dict[str, Any] = {}
        if v.get("name"):
            band["name"] = v["name"]
        if v.get("data_type"):
            band["data_type"] = v["data_type"]
        if v.get("unit"):
            band["unit"] = v["unit"]
        if nodata not in (None, ""):
            band["nodata"] = nodata
        if band:
            bands.append(band)
    return bands


def _file_size_bytes(value: Any) -> int | None:
    """Normalize a file size to integer bytes for the File extension.

    The File extension requires ``file:size`` to be an integer number of bytes.
    CDH authoring allows human strings like ``"500 MB"``; we parse the common
    cases and otherwise omit the field rather than emit an invalid value.
    """
    if value is None or value == "":
        return None
    if isinstance(value, int):
        return value
    s = str(value).strip().upper().replace(" ", "")
    units = {"B": 1, "KB": 1000, "MB": 1000**2, "GB": 1000**3, "TB": 1000**4}
    for suffix, factor in sorted(units.items(), key=lambda kv: -len(kv[0])):
        if s.endswith(suffix):
            number = s[: -len(suffix)]
            try:
                return int(float(number) * factor)
            except ValueError:
                return None
    try:
        return int(float(s))
    except ValueError:
        return None