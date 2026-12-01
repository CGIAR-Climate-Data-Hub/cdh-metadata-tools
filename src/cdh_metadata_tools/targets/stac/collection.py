"""A CDH record as a STAC Collection (mapping-stac.md 4, 5.1, 5.4, 6)."""

import logging
from pathlib import Path
from typing import Any

import pystac
from pystac.extensions.scientific import ScientificExtension
from pystac.extensions.version import VersionExtension
from pystac.utils import datetime_to_str

from cdh_metadata_tools.io import get
from cdh_metadata_tools.targets import Unsupported
from cdh_metadata_tools.validation import SPEC_URL

from .assets import add_alternates, add_file_size, describe
from .common import (
    ITEM_KINDS,
    bboxes,
    cdh_extension,
    interval,
    kind,
    period,
)
from .extensions import Contacts, Themes
from .items import to_items
from .processing import add_provenance
from .structures import pick
from .template import File, expand, structures_of

log = logging.getLogger(__name__)

# The release of the standard these mappings were written for. Bump it with them
MAPPED_VERSION = "v0.5.0"

PROVIDER_ROLES = {role.value for role in pystac.ProviderRole}

# The CDH vocabularies are identified by their unversioned address
VOCAB_URL = f"{SPEC_URL}/vocab"

# Copied unchanged to `cgiar-cdh:<last path segment>`
COPIED = (
    "resource_type",
    "attribution",
    "access",
    "access_note",
    "note",
    "funding",
    "series",
    "temporal.update_frequency",
    "spatial.geography",
    "cdh.domain",
    "cdh.usage.intended_uses",
    "cdh.usage.not_recommended_for",
    "climate.mip_era",
    "climate.baseline",
    "climate.bias_adjustment",
    "climate.downscaling",
)


def convert(record: dict) -> dict:
    """The record as a STAC Collection. Its Items come from `items.to_items`."""
    return to_collection(record).to_dict()


def summary(record: dict, folder: Path) -> dict:
    """What `build` would publish from a record: its assets, Items and extensions."""
    collection = to_collection(record)
    # readable extension short-names from the URIs the Collection declares
    extensions = [
        uri.split("stac-extensions.github.io/")[-1].split("/")[0]
        if "stac-extensions.github.io" in uri
        else uri
        for uri in collection.stac_extensions
    ]
    return {
        "assets": len(collection.assets),
        "items": len(to_items(record, folder)),
        "exts": ", ".join(extensions),
    }


def to_collection(record: dict) -> pystac.Collection:
    """Build a standalone Collection. Raises Unsupported if the record has no bbox."""
    version = record["cdh_schema_version"]
    # A patch release changes no field, so only the major and minor parts are compared
    if version.split(".")[:2] != MAPPED_VERSION.split(".")[:2]:
        log.warning(
            "%s is %s, and this tool maps %s. Some fields may not be carried",
            record["id"],
            version,
            MAPPED_VERSION,
        )
    collection = pystac.Collection(
        id=record["id"],
        title=record["title"],
        description=record["description"],
        license=record["license"],
        keywords=[k if isinstance(k, str) else k["term"] for k in record["keywords"]]
        or None,
        extent=_extent(record),
        providers=_providers(record),
        extra_fields=_extra_fields(record),
        stac_extensions=[cdh_extension(record)],
    )
    _add_record_fields(collection, record)
    _add_links(collection, record)
    _add_assets(collection, record)
    _add_item_assets(collection, record)
    add_provenance(collection, record)
    return collection


def _add_record_fields(collection: pystac.Collection, record: dict) -> None:
    """Contacts, themes, citation and version: the extension fields about the whole record."""
    if contacts := _contacts(record):
        collection.extra_fields["contacts"] = contacts
        Contacts.ensure_has_extension(collection, add_if_missing=True)
    if themes := _themes(record):
        collection.extra_fields["themes"] = themes
        Themes.ensure_has_extension(collection, add_if_missing=True)
    publications = _publications(record)
    if "doi" in record or "citation" in record or publications:
        citation = _citation(record.get("citation"), record["title"])
        sci = ScientificExtension.ext(collection, add_if_missing=True)
        sci.apply(doi=record.get("doi"), citation=citation)
        if publications:
            # Written directly: pystac's Publication emits `citation: null` for a bare DOI
            collection.extra_fields["sci:publications"] = publications
    # NOTE: `previous_version` needs superseded releases published first
    VersionExtension.ext(collection, add_if_missing=True).apply(
        version=str(record["version"]), deprecated=record.get("deprecated")
    )


def _add_links(collection: pystac.Collection, record: dict) -> None:
    """Carry the record's own links: a website, a licence page, a service."""
    for link in record.get("additional_links", []):
        # NOTE: a link naming another record by `id` waits until ids resolve to URLs
        if "url" in link:
            extra = pick(link, "description")
            title = link.get("title")
            collection.add_link(
                pystac.Link(link["rel"], link["url"], title=title, extra_fields=extra)
            )


def _add_assets(collection: pystac.Collection, record: dict) -> None:
    """Add every entry that is published on the Collection itself (mapping 5)."""
    for entry in record["data"]:
        _add_indexes(collection, record, entry)
        match kind(record, entry):
            case "asset":
                describe(_add_asset(collection, entry), record, entry)
            case "files":
                for file in _expanded(record, entry, entry["href_template"]):
                    asset = _add_asset(collection, entry, file)
                    describe(asset, record, entry, file.coords.get("variable"))
    for entry in record.get("additional_assets", []):
        asset = _add_asset(collection, entry)
        # A sidecar that documents the data is also a link, so a client can follow it
        if "describedby" in entry.get("roles", []):
            link = pystac.Link(
                "describedby", asset.href, entry.get("media_type"), entry["name"]
            )
            collection.add_link(link)


def _add_item_assets(collection: pystac.Collection, record: dict) -> None:
    """Describe each entry published as Items (items.py) once, as the asset its Items share."""
    shared = {
        entry["name"]: entry
        for entry in record["data"]
        if kind(record, entry) in ITEM_KINDS
    }
    if shared:
        definitions: dict[str, pystac.ItemAssetDefinition | dict[str, Any]] = {
            name: pystac.ItemAssetDefinition.create(
                title=name,
                description=entry.get("description"),
                media_type=entry.get("media_type"),
                roles=["data"],
            )
            for name, entry in shared.items()
        }
        collection.item_assets = definitions
        # Read them back: pystac only lets a definition the Collection owns declare an extension
        for name, definition in collection.item_assets.items():
            describe(definition, record, shared[name])


def _add_asset(
    collection: pystac.Collection, entry: dict, file: File | None = None
) -> pystac.Asset:
    """Add a data or additional entry as a Collection asset (mapping 5.1).

    `file` is one file of a templated entry, which is added under the entry's name and its own.
    """
    path = file.href if file else ""
    name = f"{entry['name']}-{file.key}" if file else entry["name"]
    asset = pystac.Asset(
        href=entry["locations"][0]["url"] + path,
        # An entry has no title of its own. Its name is the label its author chose
        title=name,
        description=entry.get("description"),
        media_type=entry.get("media_type"),
        roles=entry.get("roles", ["data"]),
    )
    collection.add_asset(name, asset)
    add_file_size(asset, entry)
    add_alternates(asset, entry["locations"], path)
    return asset


def _publications(record: dict) -> list[dict]:
    """`related_publications[]` as `sci:publications`. Each has a DOI, a citation, or both."""
    publications = []
    for publication in record.get("related_publications", []):
        citation = _citation(publication.get("citation"))
        fields = {"doi": publication.get("doi"), "citation": citation}
        publications.append({key: value for key, value in fields.items() if value})
    return publications


def _citation(citation: dict | None, title: str | None = None) -> str | None:
    """A structured citation as the one string the scientific extension takes.

    `title` is the record's, used when the citation has none of its own.
    """
    if not citation:
        return None
    authors = "; ".join(
        author.get("organization")
        or ", ".join(filter(None, [author["family"], author.get("given")]))
        for author in citation["authors"]
    )
    parts = [
        f"{authors} ({citation['date']})",
        citation.get("title") or title,
        citation.get("publisher"),
        citation.get("url"),
    ]
    return ". ".join(part.rstrip(".") for part in parts if part)


def _extent(record: dict) -> pystac.Extent:
    try:
        boxes = bboxes(get(record, "spatial.bbox"))
    except ValueError as error:
        raise Unsupported(
            f"{record['id']}: {error}, cannot be a STAC Collection"
        ) from error
    return pystac.Extent(
        pystac.SpatialExtent(boxes), pystac.TemporalExtent([interval(record)])
    )


def _add_indexes(collection: pystac.Collection, record: dict, entry: dict) -> None:
    """Add a data entry's file indexes as Collection assets (mapping 5.4)."""
    indexes = entry.get("file_index", [])
    formats = [index["format"] for index in indexes]
    for number, index in enumerate(indexes):
        name = f"{entry['name']}-{index['format']}"
        if formats.count(index["format"]) > 1:
            name += f"-{number}"

        if "href_template" not in index:
            asset = _add_index(collection, name, index)
            # An index that opens the whole entry as one dataset carries its description
            if index["format"] != "cdh-inventory":
                describe(asset, record, entry)
            continue
        # A templated index is one file per slice. NOTE: a slice is not described yet,
        # and its key alone says which slice it is: the CDH encoding schema forbids
        # `cgiar-cdh:partition` on a Collection asset, though mapping 5.4 asks for it
        for file in _expanded(record, entry, index["href_template"]):
            _add_index(collection, f"{name}-{file.key}", index, file.href)


def _expanded(record: dict, entry: dict, template: str) -> list[File]:
    """The files a template lists. One that cannot be expanded is skipped with a warning."""
    try:
        return expand(template, structures_of(record, entry))
    except ValueError as error:
        log.warning("%s: skipped files of '%s': %s", record["id"], entry["name"], error)
        return []


def _add_index(
    collection: pystac.Collection, name: str, index: dict, path: str = ""
) -> pystac.Asset:
    asset = pystac.Asset(
        href=index["locations"][0]["url"] + path,
        title=index.get("title") or index["format"],
        media_type=index.get("media_type"),
        roles=["file_index"],
    )
    collection.add_asset(name, asset)
    add_alternates(asset, index["locations"], path)
    if index["format"] == "stac-geoparquet":
        # The file holds Items, so a STAC client is pointed at it as it would be at an API
        media_type = index.get("media_type", pystac.MediaType.VND_APACHE_PARQUET)
        collection.add_link(pystac.Link("items", asset.href, media_type, asset.title))
    return asset


def _providers(record: dict) -> list[pystac.Provider]:
    """Contacts holding a STAC provider role. `_contacts` carries everyone in full.

    Contacts that share an organization are one provider holding all their roles.
    """
    providers: dict[str, pystac.Provider] = {}
    for contact in record["contact"]:
        roles = [
            pystac.ProviderRole(r) for r in contact["roles"] if r in PROVIDER_ROLES
        ]
        if not roles:
            continue
        name = contact["organization"]
        if name in providers:
            held = providers[name].roles or []
            providers[name].roles = held + [r for r in roles if r not in held]
            providers[name].url = providers[name].url or contact.get("url")
        else:
            providers[name] = pystac.Provider(name, roles=roles, url=contact.get("url"))
    return list(providers.values())


def _contacts(record: dict) -> list[dict]:
    """Every contact, with the email, roles and identifier a provider cannot hold."""
    contacts = []
    for contact in record["contact"]:
        fields = {
            # The extension requires a name, so an organization stands in for a missing one
            "name": contact.get("name") or contact["organization"],
            "organization": contact["organization"],
            "roles": contact["roles"],
        }
        if identifier := contact.get("orcid") or contact.get("ror"):
            fields["identifier"] = identifier
        if "email" in contact:
            fields["emails"] = [{"value": contact["email"]}]
        if "url" in contact:
            # The extension requires `rel` and `type` on a contact's link
            link = {"href": contact["url"], "rel": "about", "type": "text/html"}
            fields["links"] = [link]
        contacts.append(fields)
    return contacts


def _themes(record: dict) -> list[dict]:
    """`cdh.domain`, `commodities` and linked keywords as concepts, grouped by vocabulary."""
    concepts: dict[str, list[dict]] = {}
    for vocabulary, path in (("domain", "cdh.domain"), ("commodity", "commodities")):
        for value in get(record, path) or []:
            concepts.setdefault(f"{VOCAB_URL}/{vocabulary}.json", []).append(
                {"id": value}
            )
    for keyword in record["keywords"]:
        # A keyword with no `scheme` is free text, and stays in `keywords` only
        if isinstance(keyword, dict) and "scheme" in keyword:
            concept = {"id": keyword["term"]}
            if "uri" in keyword:
                concept["url"] = keyword["uri"]
            concepts.setdefault(keyword["scheme"], []).append(concept)
    return [{"scheme": scheme, "concepts": found} for scheme, found in concepts.items()]


def _extra_fields(record: dict) -> dict:
    fields = {
        f"cgiar-cdh:{path.rsplit('.', 1)[-1]}": value
        for path in COPIED
        if (value := get(record, path)) is not None
    }
    for key in ("created", "updated"):
        fields[key] = datetime_to_str(period(record[key])[0])
    return fields
