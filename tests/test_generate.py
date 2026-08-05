"""Smoke + mapping tests for the conversion pipeline."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cdh_metadata_tools.io import read_mcf
from cdh_metadata_tools.model import CDHRecord
from cdh_metadata_tools.schemas import SCHEMAS, get_schema
from cdh_metadata_tools.schemas.stac import STACOutputSchema

DATA = Path(__file__).parent
EXAMPLE = DATA.parent / "examples" / "example-dataset.yaml"
MAPSPAM = DATA / "data" / "mapspam2020.yaml"


@pytest.fixture
def record() -> CDHRecord:
    return CDHRecord.from_mcf(read_mcf(EXAMPLE))


@pytest.fixture
def mapspam() -> CDHRecord:
    return CDHRecord.from_mcf(read_mcf(MAPSPAM))


def test_example_parses(record: CDHRecord) -> None:
    assert record.id == "cdh-example-precip-anomaly"
    assert record.is_geospatial is True


@pytest.mark.parametrize("name", sorted(SCHEMAS))
def test_write_is_valid_json(record: CDHRecord, name: str) -> None:
    out = json.loads(get_schema(name).write(record))
    assert out["id"] == record.id


# -- STAC: Collection structure -----------------------------------------
def test_stac_is_collection(record: CDHRecord) -> None:
    col = get_schema("stac").encode(record)
    assert col["type"] == "Collection"
    assert col["extent"]["spatial"]["bbox"] == [[21.8, -11.7, 51.4, 18.0]]
    # reduced-precision years expand to full RFC 3339 (inclusive end)
    assert col["extent"]["temporal"]["interval"] == [
        ["2021-01-01T00:00:00Z", "2040-12-31T23:59:59Z"]
    ]
    # providers are top-level on a Collection, not under properties
    assert "providers" in col
    assert "properties" not in col


def test_stac_datacube_and_themes(record: CDHRecord) -> None:
    col = get_schema("stac").encode(record)
    assert any("datacube" in e for e in col["stac_extensions"])
    dims = col["cube:dimensions"]
    assert dims["time"]["type"] == "temporal"
    assert dims["scenario"]["values"] == ["ssp245", "ssp585"]
    var = col["cube:variables"]["precip_anomaly"]
    assert var["type"] == "data"
    assert var["unit"] == "mm"
    # data_type must NOT leak into cube:variables
    assert "data_type" not in var
    assert "cgiar-cdh:data_type" not in var
    assert any(t["scheme"].endswith("domain.json") for t in col["themes"])


def test_stac_climate_summaries(record: CDHRecord) -> None:
    col = get_schema("stac").encode(record)
    assert col["cgiar-cdh:mip_era"] == "CMIP6"
    assert col["summaries"]["cgiar-cdh:scenarios"] == ["ssp245", "ssp585"]


def test_stac_classification(record: CDHRecord) -> None:
    col = get_schema("stac").encode(record)
    assert any("classification" in e for e in col["stac_extensions"])
    # classes attach to the relevant variable, not to unrelated ones
    classified = col["cube:variables"]["suitability_class"]
    assert "classification:classes" not in col["cube:variables"]["precip_anomaly"]
    classes = classified["classification:classes"]
    assert len(classes) == 3
    assert classes[0] == {
        "value": 0,
        "title": "Unsuitable",
        "description": "Not suitable for cultivation under this scenario.",
    }
    # long lists live in a describedby sidecar -> rel=describedby link
    assert any(link["rel"] == "describedby" for link in col["links"])


def test_ogc_classification_via_link(record: CDHRecord) -> None:
    # OGC Records surfaces classes as a describedby link, not inline
    rec = get_schema("ogc-records").encode(record)
    assert any(link["rel"] == "describedby" for link in rec["links"])


# -- STAC: real MapSPAM record -------------------------------------------
def test_mapspam_collection(mapspam: CDHRecord) -> None:
    col = get_schema("stac").encode(mapspam)
    assert col["id"] == "spam2020"
    assert col["extent"]["spatial"]["bbox"] == [[-180, -90, 180, 90]]
    # top-level doi (not nested under citation) is picked up
    assert col["sci:doi"] == "10.7910/DVN/SWPENT"
    # the non-templated Zarr entry is a Collection asset with alternate S3
    assert "zarr" in col["assets"]
    assert "alternate" in col["assets"]["zarr"]
    # the templated COG entry is NOT a Collection asset
    assert "cogs" not in col["assets"]
    # crop + technology dimensions present
    assert set(col["cube:dimensions"]) == {"crop", "technology"}


def test_mapspam_item_expansion(mapspam: CDHRecord) -> None:
    items = STACOutputSchema().encode_items(mapspam)
    # href_template "spam2020-{technology}-{variable}.tif":
    # 3 technologies x 4 variables = 12 items
    assert len(items) == 12
    hrefs = {it["assets"]["cogs"]["href"] for it in items}
    assert any(h.endswith("spam2020-irrigated-yield.tif") for h in hrefs)
    # raster:bands carry variable data_type + nodata on the raster asset
    band = items[0]["assets"]["cogs"]["raster:bands"][0]
    assert band["data_type"] == "float32"
    assert band["nodata"] == -9999


# -- OGC API - Records ---------------------------------------------------
def test_mapspam_projection_and_processing(mapspam: CDHRecord) -> None:
    col = get_schema("stac").encode(mapspam)
    exts = col["stac_extensions"]
    assert any("projection" in e for e in exts)
    assert any("processing" in e for e in exts)

    # projection code lands on assets
    assert col["assets"]["zarr"]["proj:code"] == "EPSG:4326"

    # source step -> collection-level processing fields
    assert col["processing:lineage"].startswith("Original MAPSPAM")
    assert col["processing:datetime"] == "2026-04-22T00:00:00Z"
    assert col["processing:software"] == {"mapspamc": "v0.0.2"}

    # code.url -> processing-expression (with code_version); derived_from link
    rels = [link["rel"] for link in col["links"]]
    assert "processing-expression" in rels
    assert "derived_from" in rels
    pe = next(x for x in col["links"] if x["rel"] == "processing-expression")
    assert pe["cgiar-cdh:code_version"] == "v0.0.2"

    # zarr asset references the cloud-optimize step -> asset-level lineage
    assert "processing:lineage" in col["assets"]["zarr"]


def test_ogc_processing(mapspam: CDHRecord) -> None:
    rec = get_schema("ogc-records").encode(mapspam)
    assert "cgiar-cdh:processing" in rec["properties"]
    assert any(link["rel"] == "processing-expression" for link in rec["links"])


def test_report_and_warnings(mapspam: CDHRecord) -> None:
    from cdh_metadata_tools.report import build_report, format_report

    rep = build_report(mapspam)
    assert rep["identity"]["id"] == "spam2020"
    assert rep["outputs"]["stac_items"] == 12
    assert rep["outputs"]["primary"] == "stac"
    assert rep["warnings"] == []  # MapSPAM is complete
    assert "STAC items" in format_report(rep)

    # a bare record should surface completeness warnings
    bare = CDHRecord.from_mcf({"id": "x"})
    warns = build_report(bare)["warnings"]
    assert any("license" in w for w in warns)
    assert any("licensor" in w for w in warns)


def test_ogc_records_core_mapping(record: CDHRecord) -> None:
    rec = get_schema("ogc-records").encode(record)
    props = rec["properties"]
    assert props["type"] == "dataset"
    assert props["time"]["interval"] == ["2021-01-01T00:00:00Z", "2040-12-31T23:59:59Z"]
    assert props["contacts"][0]["organization"].startswith("Alliance")
    assert any(link["rel"] == "enclosure" for link in rec["links"])
    assert props["cgiar-cdh:mip_era"] == "CMIP6"
    assert any(t["scheme"].endswith("domain.json") for t in props["themes"])


def test_datetimes_are_rfc3339(mapspam: CDHRecord) -> None:
    """Every emitted datetime must parse as RFC 3339."""
    from datetime import datetime

    def parse(v: str) -> None:
        datetime.fromisoformat(v.replace("Z", "+00:00"))

    col = get_schema("stac").encode(mapspam)
    for v in col["extent"]["temporal"]["interval"][0]:
        if v is not None:
            parse(v)
    for it in STACOutputSchema().encode_items(mapspam):
        dt = it["properties"]["datetime"]
        if dt is not None:
            parse(dt)


def test_pystac_structural(record: CDHRecord, mapspam: CDHRecord) -> None:
    """Offline structural validation via the pystac object model."""
    import pystac

    for rec in (record, mapspam):
        pystac.Collection.from_dict(get_schema("stac").encode(rec))
        for item in STACOutputSchema().encode_items(rec):
            pystac.Item.from_dict(item)


def test_pystac_schema_validation(mapspam: CDHRecord) -> None:
    """Full JSON-Schema validation (core + extensions).

    Requires network access to the STAC schema hosts; skipped automatically
    when they are unreachable (e.g. an offline sandbox). Runs for real in CI.
    """
    import pystac
    from pystac.validation import validate_dict

    col = get_schema("stac").encode(mapspam)
    try:
        validate_dict(col)
    except pystac.validation.stac_validator.GetSchemaError:
        pytest.skip("STAC schema hosts unreachable (offline)")
