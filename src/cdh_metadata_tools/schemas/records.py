"""OGC API - Records output schema (recordGeoJSON).

Implements the *core* of ``spec/crosswalk.md`` OGC column. MVP scope: core +
contacts + citation + a few cgiar-cdh properties. Themes expansion and the
remaining cgiar-cdh/dct/dcat properties are marked as TODO.
"""

from __future__ import annotations

from typing import Any

from pystac.utils import datetime_to_str

from cdh_metadata_tools.model import CDHRecord
from cdh_metadata_tools.schemas.base import BaseOutputSchema
from cdh_metadata_tools.schemas.common import (
    build_contacts,
    build_themes,
    citation_string,
    describedby_links,
    doi,
    doi_url,
    keyword_term,
    predecessor_link,
    processing_links,
)
from cdh_metadata_tools.schemas.spatial import bbox_to_polygon, first_bbox
from cdh_metadata_tools.schemas.temporal import coverage, to_rfc3339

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
            props["keywords"] = [keyword_term(k) for k in record.keywords]

        # temporal -> `time` (instant or interval)
        time = _time(record)
        if time is not None:
            props["time"] = time

        contacts = build_contacts(record.contact)
        if contacts:
            props["contacts"] = contacts

        if record.citation:
            props["cgiar-cdh:citation"] = citation_string(record)
        if record.cdh and record.cdh.domain:
            props["cgiar-cdh:domain"] = record.cdh.domain
        # EU accessRights NAL (GeoDCAT); omit == public
        if record.access and record.access != "public":
            props["dct:accessRights"] = record.access
        if record.access_note:
            props["cgiar-cdh:access_note"] = record.access_note
        if record.note:
            props["cgiar-cdh:note"] = record.note
        if record.previous_version:
            props["cgiar-cdh:previous_version"] = record.previous_version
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
        if cite := doi(record):
            links.append({"rel": "cite-as", "href": doi_url(cite)})
        if predecessor := predecessor_link(record):
            links.append(predecessor)
        for extra in record.additional_links:
            if extra.url:
                links.append({"rel": extra.rel or "related", "href": extra.url})
        links.extend(describedby_links(record))
        links.extend(processing_links(record))
        return links


def _time(record: CDHRecord) -> dict[str, Any] | None:
    """OGC ``time``: a single authored date is an instant, a span an interval."""
    if record.temporal and record.temporal.date:
        return {"timestamp": to_rfc3339(record.temporal.date)}
    start, end = coverage(record)
    if not (start or end):
        return None
    # OGC uses ".." for an open interval end
    return {
        "interval": [
            datetime_to_str(start) if start else "..",
            datetime_to_str(end) if end else "..",
        ]
    }
