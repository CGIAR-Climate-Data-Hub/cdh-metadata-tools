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

from typing import Annotated, Any

from pydantic import (
    BaseModel,
    ByteSize,
    ConfigDict,
    Field,
    FiniteFloat,
    StringConstraints,
    field_validator,
)

# blank strings reach output as hrefs; minLength alone would let "   " through
NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]

# raster:bands accepts these in lowercase only; the pattern runs before to_lower
NoDataString = Annotated[
    str,
    StringConstraints(to_lower=True, pattern=r"(?i)^(nan|inf|-inf)$"),
]


# the id becomes a directory and file name under --output, so path separators
# and traversal have to be refused before they are written; "" is the unfilled
# template, which validation.py reports as missing rather than malformed
RecordId = Annotated[str, StringConstraints(pattern=r"^$|^[A-Za-z0-9][\w.-]*$")]


class _Base(BaseModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)


class Contact(_Base):
    name: str | None = None
    roles: list[str] = Field(default_factory=list)
    email: str | None = None
    organization: str | None = None
    url: NonEmptyStr | None = None


class Citation(_Base):
    title: str | None = None
    authors: list[str] = Field(default_factory=list)
    date: str | None = None
    publisher: str | None = None
    url: NonEmptyStr | None = None


class Series(_Base):
    name: str | None = None
    url: NonEmptyStr | None = None


class Spatial(_Base):
    # STAC and OGC both take the extent as WGS84 regardless of the data's crs
    bbox: list[list[FiniteFloat]] = Field(default_factory=list)
    geography: list[str] = Field(default_factory=list)
    crs: str | None = None
    geometry_column: str | None = None
    resolution: list[dict[str, Any]] = Field(default_factory=list)

    @field_validator("bbox", mode="before")
    @classmethod
    def _boxes(cls, v: Any) -> Any:
        """Authoring allows a bare [xmin, ymin, xmax, ymax]; store a list of boxes."""
        if v and not isinstance(v[0], (list, tuple)):
            return [v]
        return v

    @field_validator("bbox", mode="after")
    @classmethod
    def _in_range(cls, boxes: list[list[float]]) -> list[list[float]]:
        """Out-of-range coordinates reach output as a plausible-looking extent
        that matches nothing, so reject them here. west > east is legal: that
        is an antimeridian crossing (RFC 7946 5.2)."""
        for box in boxes:
            if len(box) not in (4, 6):
                raise ValueError(f"bbox {box} has {len(box)} values, expected 4 or 6")
            west, south, east, north = (
                (box[0], box[1], box[3], box[4]) if len(box) == 6 else box
            )
            if not (-180 <= west <= 180 and -180 <= east <= 180):
                raise ValueError(f"bbox {box}: longitude outside [-180, 180]")
            if not (-90 <= south <= north <= 90):
                raise ValueError(
                    f"bbox {box}: latitude outside [-90, 90] or south > north"
                )
        return boxes


class Temporal(_Base):
    date: str | None = None
    start_date: str | None = None
    end_date: str | None = None


class Location(_Base):
    url: NonEmptyStr
    title: str | None = None


class Asset(_Base):
    name: str | None = None
    locations: list[Location] = Field(default_factory=list)
    roles: list[str] = Field(default_factory=list)
    description: str | None = None
    media_type: str | None = None
    file_size: ByteSize | None = None


class AdditionalAsset(Asset):
    pass


class DataAsset(Asset):
    roles: list[str] = Field(default_factory=lambda: ["data"])
    href_template: str | None = None
    processing_steps: list[str] = Field(default_factory=list)
    # YAML .nan/.inf serialize to JSON null, which raster:bands rejects
    nodata: NoDataString | int | FiniteFloat | None = Field(
        default=None,
        union_mode="left_to_right",
    )


class Link(_Base):
    name: str | None = None
    rel: str | None = None
    url: NonEmptyStr | None = None
    description: str | None = None


class Usage(_Base):
    """v0.3.0 moved both under ``cdh.usage``; they map out separately."""

    intended_uses: list[str] = Field(default_factory=list)
    not_recommended_for: list[dict[str, Any]] = Field(default_factory=list)


class CDHBlock(_Base):
    domain: list[str] = Field(default_factory=list)
    usage: Usage | None = None


class CDHRecord(_Base):
    # --- core (required in the standard) ---
    id: RecordId = ""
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
    deprecated: bool | None = None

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
    joins: list[dict[str, Any]] = Field(default_factory=list)
    processing: list[dict[str, Any]] = Field(default_factory=list)
    data: list[DataAsset] = Field(default_factory=list)
    additional_assets: list[AdditionalAsset] = Field(default_factory=list)
    additional_links: list[Link] = Field(default_factory=list)

    @property
    def is_geospatial(self) -> bool:
        """A record routes to STAC when it carries a spatial extent.

        Per the crosswalk, spatial fields are ``N/A`` for OGC Records and the
        presence of ``spatial.bbox`` is what routes a record to STAC.
        """
        return bool(self.spatial and self.spatial.bbox)

    @classmethod
    def from_mcf(cls, mcf: dict[str, Any]) -> CDHRecord:
        return cls.model_validate(mcf)
