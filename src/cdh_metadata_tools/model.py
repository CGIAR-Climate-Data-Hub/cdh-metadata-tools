"""Typed internal model of a CDH metadata record.

This is the intermediate representation between the raw authoring YAML and the
output encoders. It is intentionally lenient: every field is optional with a
sensible default and unknown keys are preserved (``extra="allow"``) so that a
partially filled template still parses and forward-compatible fields survive a
round trip. Validation of *completeness* is the job of ``validation.py`` /
the JSON Schema, not of this model.

Field names follow ``templates/full-standard.yaml`` in cdh-metadata-standard.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class _Base(BaseModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)


class Contact(_Base):
    name: str | None = None
    roles: list[str] = Field(default_factory=list)
    email: str | None = None
    organization: str | None = None
    url: str | None = None


class Citation(_Base):
    title: str | None = None
    authors: list[str] = Field(default_factory=list)
    date: str | None = None
    publisher: str | None = None
    url: str | None = None
    doi: str | None = None


class Series(_Base):
    name: str | None = None
    url: str | None = None


class Spatial(_Base):
    # [xmin, ymin, xmax, ymax] or a list of such boxes
    bbox: list[Any] = Field(default_factory=list)
    geography: list[str] = Field(default_factory=list)
    crs: str | None = None
    geometry_column: str | None = None
    resolution: list[dict[str, Any]] = Field(default_factory=list)


class Temporal(_Base):
    date: str | None = None
    start_date: str | None = None
    end_date: str | None = None


class Location(_Base):
    url: str | None = None
    title: str | None = None


class DataAsset(_Base):
    name: str | None = None
    locations: list[Location] = Field(default_factory=list)
    href_template: str | None = None
    processing_steps: list[str] = Field(default_factory=list)
    roles: list[str] = Field(default_factory=list)
    description: str | None = None
    media_type: str | None = None
    file_size: Any | None = None
    nodata: Any | None = None


class Link(_Base):
    name: str | None = None
    rel: str | None = None
    url: str | None = None
    description: str | None = None


class CDHBlock(_Base):
    domain: list[str] = Field(default_factory=list)
    not_recommended_for: list[dict[str, Any]] = Field(default_factory=list)


class CDHRecord(_Base):
    # --- core (required in the standard) ---
    id: str = ""
    title: str = ""
    description: str = ""
    license: str = ""
    resource_type: str = ""
    keywords: list[Any] = Field(default_factory=list)

    # --- core (optional / conditional) ---
    access: str | None = None
    access_note: str | None = None
    note: str | None = None
    doi: str | None = None
    created: str | None = None
    updated: str | None = None
    version: str | None = None
    previous_version: str | None = None

    contact: list[Contact] = Field(default_factory=list)
    citation: Citation | None = None
    related_publications: list[dict[str, Any]] = Field(default_factory=list)
    series: Series | None = None
    funding: list[dict[str, Any]] = Field(default_factory=list)

    # --- spatial / temporal ---
    spatial: Spatial | None = None
    temporal: Temporal | None = None

    # --- data description ---
    dimensions: list[dict[str, Any]] = Field(default_factory=list)
    variables: list[dict[str, Any]] = Field(default_factory=list)
    classes: list[dict[str, Any]] = Field(default_factory=list)

    # --- CDH-specific / thematic ---
    cdh: CDHBlock | None = None
    climate: dict[str, Any] | None = None
    commodities: list[str] = Field(default_factory=list)

    # --- provenance / assets / links ---
    processing: list[dict[str, Any]] = Field(default_factory=list)
    data: list[DataAsset] = Field(default_factory=list)
    additional_assets: list[dict[str, Any]] = Field(default_factory=list)
    additional_links: list[Link] = Field(default_factory=list)

    @property
    def is_geospatial(self) -> bool:
        """A record routes to STAC when it carries a spatial extent.

        Per the crosswalk, spatial fields are ``N/A`` for OGC Records and the
        presence of ``spatial.bbox`` is what routes a record to STAC.
        """
        return bool(self.spatial and self.spatial.bbox)

    @classmethod
    def from_mcf(cls, mcf: dict[str, Any]) -> "CDHRecord":
        return cls.model_validate(mcf)
