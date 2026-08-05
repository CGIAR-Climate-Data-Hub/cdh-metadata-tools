"""OGC API - Records output schema (recordGeoJSON).

Implements the *core* of ``spec/crosswalk.md`` OGC column. MVP scope: core +
contacts + citation + a few cgiar-cdh properties. Themes expansion and the
remaining cgiar-cdh/dct/dcat properties are marked as TODO.
"""

from __future__ import annotations

from typing import Any

from cdh_metadata_tools.model import CDHRecord
from cdh_metadata_tools.schemas.base import (
    BaseOutputSchema,
    bbox_to_polygon,
    build_themes,
    first_bbox,
    to_rfc3339,
)
from cdh_metadata_tools.schemas.stac import (
    _citation_string,
    _describedby_links,
    _doi,
    _doi_url,
    _keyword_term,
    _processing_links,
)

CONFORMS_TO = [
    "http://www.opengis.net/spec/ogcapi-records-1/1.0/req/record-core",
]


class OGCRecordsOutputSchema(BaseOutputSchema):
    name = "ogc-records"
    description = "OGC API - Records record (recordGeoJSON)"
    outputformat = "json"

    def encode(self, record: CDHRecord) -> dict[str, Any]:
        bbox = first_bbox(record)
        rec: dict[str, Any] = {
            "id": record.id,
            "type": "Feature",
            "conformsTo": CONFORMS_TO,
            "geometry": bbox_to_polygon(bbox) if bbox else None,
            "properties": self._properties(record),
            "links": self._links(record),
        }
        return rec

    def _properties(self, record: CDHRecord) -> dict[str, Any]:
        props: dict[str, Any] = {
            "type": record.resource_type or "dataset",
            "title": record.title,
            "description": record.description,
            "license": record.license,
        }
        if record.created:
            props["created"] = record.created
        if record.updated:
            props["updated"] = record.updated
        if record.keywords:
            props["keywords"] = [_keyword_term(k) for k in record.keywords]

        # temporal -> `time` (instant or interval)
        time = _time(record)
        if time is not None:
            props["time"] = time

        contacts = _contacts(record)
        if contacts:
            props["contacts"] = contacts

        if record.citation:
            props["cgiar-cdh:citation"] = _citation_string(record)
        if record.cdh and record.cdh.domain:
            props["cgiar-cdh:domain"] = record.cdh.domain
        if record.access:
            # EU accessRights NAL (GeoDCAT); omit == public
            if record.access != "public":
                props["dct:accessRights"] = record.access
        if record.access_note:
            props["cgiar-cdh:access_note"] = record.access_note
        if record.note:
            props["cgiar-cdh:note"] = record.note
        if record.version:
            props["version"] = record.version

        # themes (same model as STAC), from domain/commodities/linked keywords
        themes = build_themes(record)
        if themes:
            props["themes"] = themes

        # data-description fields live under the CDH namespace in OGC Records
        if record.dimensions:
            props["cgiar-cdh:dimensions"] = record.dimensions
        if record.variables:
            props["cgiar-cdh:variables"] = record.variables

        # climate extension
        c = record.climate or {}
        if c.get("mip_era"):
            props["cgiar-cdh:mip_era"] = c["mip_era"]
        if c.get("scenarios"):
            props["cgiar-cdh:scenarios"] = c["scenarios"]
        if c.get("models"):
            props["cgiar-cdh:models"] = c["models"]

        if record.processing:
            props["cgiar-cdh:processing"] = record.processing

        # TODO(crosswalk): dct:spatial (geography IRIs), dcat:inSeries (series)
        return props

    def _links(self, record: CDHRecord) -> list[dict[str, Any]]:
        links: list[dict[str, Any]] = []
        # first location of each data entry -> enclosure
        for d in record.data:
            if d.locations and d.locations[0].url:
                link: dict[str, Any] = {
                    "rel": "enclosure",
                    "href": d.locations[0].url,
                }
                if d.media_type:
                    link["type"] = d.media_type
                if d.file_size:
                    link["length"] = d.file_size
                if d.name:
                    link["title"] = d.name
                links.append(link)
        doi = _doi(record)
        if doi:
            links.append({"rel": "cite-as", "href": _doi_url(doi)})
        if record.previous_version:
            links.append(
                {"rel": "predecessor-version", "href": record.previous_version}
            )
        for link in record.additional_links:
            if link.url:
                links.append({"rel": link.rel or "related", "href": link.url})
        links.extend(_describedby_links(record))
        links.extend(_processing_links(record))
        return links


def _time(record: CDHRecord) -> Any:
    t = record.temporal
    if not t:
        return None
    if t.date:
        return {"timestamp": to_rfc3339(t.date)}
    if t.start_date or t.end_date:
        # OGC uses ".." for an open interval end
        end = to_rfc3339(t.end_date, end=True) or ".."
        return {"interval": [to_rfc3339(t.start_date), end]}
    return None


def _contacts(record: CDHRecord) -> list[dict[str, Any]]:
    contacts = []
    for c in record.contact:
        entry: dict[str, Any] = {}
        if c.name:
            entry["name"] = c.name
        if c.organization:
            entry["organization"] = c.organization
        if c.email:
            entry["emails"] = [{"value": c.email}]
        if c.url:
            entry["links"] = [{"href": c.url}]
        if c.roles:
            entry["roles"] = c.roles
        if entry:
            contacts.append(entry)
    return contacts
