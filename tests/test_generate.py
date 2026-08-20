"""Smoke + mapping tests for the conversion pipeline."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import orjson
import pystac
import pytest
from pydantic import ValidationError

from cdh_metadata_tools.io import read_mcf
from cdh_metadata_tools.model import CDHRecord
from cdh_metadata_tools.report import build_report
from cdh_metadata_tools.schemas import get_schema
from cdh_metadata_tools.schemas.spatial import bbox_to_polygon, bbox_union
from cdh_metadata_tools.schemas.stac import STACOutputSchema, _asset_key

DATA = Path(__file__).parent
EXAMPLE = DATA.parent / "examples" / "example-dataset.yaml"
MAPSPAM = DATA / "data" / "mapspam2020.yaml"
GLW4 = DATA / "data" / "glw4-2020.yaml"

RECORDS = {"record": EXAMPLE, "mapspam": MAPSPAM, "glw4": GLW4}


@pytest.fixture
def record() -> CDHRecord:
    return CDHRecord.from_mcf(read_mcf(EXAMPLE))


@pytest.fixture
def mapspam() -> CDHRecord:
    return CDHRecord.from_mcf(read_mcf(MAPSPAM))


@pytest.fixture
def glw4() -> CDHRecord:
    return CDHRecord.from_mcf(read_mcf(GLW4))


def _record(**overrides: Any) -> CDHRecord:
    """A minimal encodable record; an override of ``None`` drops that key."""
    mcf = {
        "id": "x",
        "description": "d",
        "license": "CC-BY-4.0",
        "spatial": {"bbox": [0, 0, 1, 1]},
        "temporal": {"date": "2020"},
        **overrides,
    }
    return CDHRecord.from_mcf({k: v for k, v in mcf.items() if v is not None})


def _entry(
    name: str = "d1", url: str = "https://example.test/a.tif", **fields: Any
) -> dict[str, Any]:
    """A ``data[]`` entry, raster unless ``media_type`` overrides it."""
    return {
        "name": name,
        "locations": [{"url": url}],
        "media_type": "image/tiff",
        **fields,
    }


def _zarr() -> dict[str, Any]:
    """A store, so it stays a Collection asset and the record has no Items."""
    return _entry(
        "zarr", "https://example.test/a.zarr", media_type="application/vnd.zarr"
    )


# -- STAC: Collection structure -----------------------------------------
def test_stac_datacube_and_themes(record: CDHRecord) -> None:
    col = get_schema("stac").encode(record)
    assert any("datacube" in e for e in col["stac_extensions"])
    dims = col["cube:dimensions"]
    assert dims["time"]["type"] == "temporal"
    assert dims["time"]["extent"] == [
        "2021-01-01T00:00:00Z",
        "2040-12-31T23:59:59Z",
    ]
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
    # Classes attach to the band, the one placement the extension validates.
    assert "classification:classes" not in col["cube:variables"]["precip_anomaly"]
    assert "classification:classes" not in col["cube:variables"]["suitability_class"]
    item = STACOutputSchema().encode_items(record)[0]
    assert any("classification" in e for e in item["stac_extensions"])
    bands = item["assets"]["ssp245"]["raster:bands"]
    classified = next(b for b in bands if "classification:classes" in b)
    classes = classified["classification:classes"]
    assert len(classes) == 3
    # classification v2 requires an integer value and a slug name; the CDH
    # label is the human-readable title
    assert classes[0] == {
        "value": 0,
        "name": "Unsuitable",
        "title": "Unsuitable",
        "description": "Not suitable for cultivation under this scenario.",
    }
    # long lists live in a describedby sidecar -> rel=describedby link
    describedby = next(link for link in col["links"] if link["rel"] == "describedby")
    assert describedby["type"] == "application/json"


def test_item_classification_is_on_selected_band() -> None:
    record = _record(
        variables=[
            {"name": "continuous", "data_type": "float32"},
            {"name": "classified", "data_type": "uint8"},
        ],
        classes=[
            {"variable": "classified", "values": [{"value": 1, "label": "Present"}]}
        ],
        data=[_entry("cogs", "https://example.test/", href_template="{variable}.tif")],
    )
    item = STACOutputSchema().encode_items(record)[0]
    # one asset per variable, each describing only its own band
    assert set(item["assets"]) == {"continuous", "classified"}
    band = item["assets"]["classified"]["raster:bands"][0]
    assert band["classification:classes"][0]["name"] == "Present"
    assert (
        "classification:classes" not in item["assets"]["continuous"]["raster:bands"][0]
    )
    assert any("classification/v2.0.0" in uri for uri in item["stac_extensions"])


# -- STAC: real MapSPAM record -------------------------------------------
def test_mapspam_collection(mapspam: CDHRecord) -> None:
    col = get_schema("stac").encode(mapspam)
    # top-level doi (not nested under citation) is picked up
    assert col["sci:doi"] == "10.7910/DVN/SWPENT"
    # the non-templated Zarr entry is a Collection asset with alternate S3
    assert "zarr" in col["assets"]
    assert "alternate" in col["assets"]["zarr"]


def test_mapspam_item_expansion(mapspam: CDHRecord) -> None:
    """One Item; href_template combinations become asset keys, not Items."""
    items = STACOutputSchema().encode_items(mapspam)
    assert len(items) == 1
    assets = items[0]["assets"]
    # "spam2020-{technology}-{variable}.tif": 3 technologies x 4 variables
    assert len(assets) == 12
    assert assets["irrigated_yield"]["href"].endswith("spam2020-irrigated-yield.tif")
    # each asset describes only the variable selected in its href
    for key, asset in assets.items():
        bands = asset["raster:bands"]
        assert len(bands) == 1
        assert bands[0]["name"] == asset["cgiar-cdh:partition"]["variable"]
        assert key.endswith(_asset_key(asset["cgiar-cdh:partition"]["variable"]))
        assert bands[0]["data_type"] == "float32"
        assert bands[0]["nodata"] == -9999


# -- OGC API - Records ---------------------------------------------------
def test_mapspam_projection_and_processing(mapspam: CDHRecord) -> None:
    col = get_schema("stac").encode(mapspam)
    exts = col["stac_extensions"]
    assert any("projection" in e for e in exts)
    assert any("processing" in e for e in exts)

    # projection code lands on assets
    assert col["assets"]["zarr"]["proj:code"] == "EPSG:4326"

    # processing fields live on the asset, not the Collection root - the
    # extension defines no root-level placement for a Collection
    assert not [k for k in col if k.startswith("processing:")]
    zarr = col["assets"]["zarr"]
    assert zarr["raster:bands"]
    assert zarr["processing:lineage"].startswith("source: Original MAPSPAM")
    # last dated step in the chain, not the source step
    assert zarr["processing:datetime"] == "2026-07-07T00:00:00Z"
    # merged across the chain, not just the source step
    assert zarr["processing:software"] == {
        "mapspamc": "v0.0.2",
        "mapspam2020.py": "47f9830",
    }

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
    assert rep["outputs"]["stac_items"] == 1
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


@pytest.mark.parametrize("name", sorted(RECORDS))
def test_pystac_schema_validation(name: str) -> None:
    """Full JSON-Schema validation (core + extensions) of every generated object.

    Requires network access to the STAC schema hosts; skipped automatically
    when they are unreachable (e.g. an offline sandbox). Runs for real in CI.
    """
    from pystac.validation import validate_dict

    rec = CDHRecord.from_mcf(read_mcf(RECORDS[name]))
    schema = STACOutputSchema()
    try:
        for doc in [schema.encode(rec), *schema.encode_items(rec)]:
            # round-trip through JSON: values legal in Python but not in JSON
            # (float nan/inf -> null) only become invalid once serialized
            validate_dict(json.loads(orjson.dumps(doc)))
    except pystac.validation.stac_validator.GetSchemaError:
        pytest.skip("STAC schema hosts unreachable (offline)")


# -- regressions ---------------------------------------------------------
def test_provider_contact_split(glw4: CDHRecord) -> None:
    """Roles map to providers where the STAC enum allows, contacts otherwise."""
    col = get_schema("stac").encode(glw4)

    # one FAO provider, not one per contact sharing the organization
    names = [p["name"] for p in col["providers"]]
    assert names.count("Food and Agriculture Organization of the United Nations") == 1
    for provider in col["providers"]:
        assert set(provider["roles"]) <= {"producer", "licensor", "processor", "host"}

    contacts = {c["name"]: c for c in col["contacts"]}
    # unmapped roles survive verbatim on the contact
    assert contacts["Dominik Wisser"]["roles"] == ["point-of-contact"]
    assert contacts["Dominik Wisser"]["emails"] == [{"value": "Dominik.Wisser@fao.org"}]
    # a contact with both mapped and unmapped roles appears in both places
    assert "The Alliance of Bioversity International and CIAT" in names
    assert contacts["Brayden Youngberg"]["roles"] == ["processor", "custodian"]


def test_item_axis_becomes_asset_keys(glw4: CDHRecord) -> None:
    """The species axis becomes asset keys, loadable as odc-stac/stackstac bands."""
    items = STACOutputSchema().encode_items(glw4)
    assert len(items) == 1
    assert set(items[0]["assets"]) == {
        "buffalo",
        "cattle",
        "chicken",
        "goat",
        "pig",
        "sheep",
    }
    assert items[0]["collection"] == "glw4-2020"


def test_item_assets_keep_every_location(glw4: CDHRecord) -> None:
    """The href_template expands across all authored locations, not just the first."""
    item = STACOutputSchema().encode_items(glw4)[0]
    asset = item["assets"]["buffalo"]
    assert asset["href"].endswith("cogs/glw4-2020-buffalo.tif")
    assert asset["alternate"]["s3"]["href"] == (
        "s3://digital-atlas/cdh/data/glw4-2020/cogs/glw4-2020-buffalo.tif"
    )


def test_processing_chain_on_items(glw4: CDHRecord) -> None:
    """source + the asset's own steps, in order, on the Item properties."""
    props = STACOutputSchema().encode_items(glw4)[0]["properties"]
    assert props["processing:lineage"] == (
        "source: Original GLW 4 release\ncloud-optimize: Optimize data for cloud storage"
    )
    assert props["processing:datetime"] == "2026-06-23T00:00:00Z"
    assert props["processing:software"] == {"glw4.py": "885ed96"}


def test_nodata_accepts_only_what_raster_bands_can_carry() -> None:
    """Lowercase nan/inf/-inf or a finite number; YAML .nan would serialize null."""
    from cdh_metadata_tools.model import DataAsset

    assert DataAsset.model_validate({"nodata": "NaN"}).nodata == "nan"
    with pytest.raises(ValueError):
        DataAsset.model_validate({"nodata": float("nan")})
    with pytest.raises(ValueError):
        DataAsset.model_validate({"nodata": "garbage"})


def test_bbox_union_is_derived_not_authored() -> None:
    """Disjoint boxes get an overall extent first, per the standard."""
    record = _record(spatial={"bbox": [[0, 0, 10, 10], [20, -5, 30, 5]]})
    bbox = get_schema("stac").encode(record)["extent"]["spatial"]["bbox"]
    assert bbox[0] == [0, -5, 30, 10]
    assert bbox[1:] == [[0, 0, 10, 10], [20, -5, 30, 5]]


def test_temporal_dimension_extent_is_chronological() -> None:
    """Values keep authored order while extent uses chronological bounds."""
    record = _record(
        temporal={"start_date": "2030", "end_date": "2050"},
        dimensions=[
            {
                "name": "time",
                "type": "temporal",
                "description": "Projection horizon",
                "values": [2050, 2030],
                "step": "P20Y",
            }
        ],
    )
    time = get_schema("stac").encode(record)["cube:dimensions"]["time"]
    assert time["values"] == ["2050", "2030"]
    assert time["extent"] == [
        "2030-01-01T00:00:00Z",
        "2050-12-31T23:59:59Z",
    ]
    assert time["step"] == "P20Y"


def _one_class_record(value: object, label: str) -> CDHRecord:
    return _record(
        variables=[{"name": "v", "data_type": "uint8", "dimensions": []}],
        classes=[{"variable": "v", "values": [{"value": value, "label": label}]}],
        data=[_entry()],
    )


def test_bool_class_values_are_dropped() -> None:
    """bool is an int subclass in Python but not an integer in JSON Schema."""
    with pytest.warns(UserWarning, match="non-integer value"):
        item = STACOutputSchema().encode_items(_one_class_record(True, "Yes"))[0]
    assert "classification:classes" not in item["assets"]["d1"]["raster:bands"][0]


def test_data_type_alias_maps_onto_the_raster_enum() -> None:
    """numpy spells this one differently; pystac's enum owns the rest."""
    record = _record(
        variables=[{"name": "v", "data_type": "complex64", "dimensions": []}],
        data=[_entry()],
    )
    item = STACOutputSchema().encode_items(record)[0]
    assert item["assets"]["d1"]["raster:bands"][0]["data_type"] == "cfloat32"


def _templated_record(values: list[str], temporal: dict | None) -> CDHRecord:
    return _record(
        temporal=temporal,
        dimensions=[{"name": "s", "type": "other", "values": values}],
        variables=[{"name": "v", "data_type": "float32"}],
        data=[_entry("cogs", "https://example.test/", href_template="{s}.tif")],
    )


def test_templated_record_without_a_date_is_rejected() -> None:
    """temporal is optional in CDH but an Item cannot exist without a time."""
    record = _templated_record(["a", "b"], None)
    with pytest.raises(ValueError, match="no temporal date or interval"):
        STACOutputSchema().encode_items(record)
    # an interval is enough, it need not be an instant
    dated = _templated_record(["a", "b"], {"start_date": "2020", "end_date": "2021"})
    item = STACOutputSchema().encode_items(dated)[0]
    assert item["properties"]["start_datetime"] == "2020-01-01T00:00:00Z"


def test_save_writes_the_whole_graph(tmp_path: Path, glw4: CDHRecord) -> None:
    """write() emits only the Collection, leaving its rel=item links dangling."""
    STACOutputSchema().save(glw4, tmp_path, validate=False)

    collection = json.loads((tmp_path / "collection.json").read_text())
    for link in collection["links"]:
        if link["rel"] in {"item", "root", "child"}:
            assert (tmp_path / link["href"]).resolve().exists(), link

    # pystac's BestPracticesLayoutStrategy: ${id}/${id}.json
    item_path = tmp_path / "glw4-2020-data" / "glw4-2020-data.json"
    item = json.loads(item_path.read_text())
    assert set(item["assets"]) == {
        "buffalo",
        "cattle",
        "chicken",
        "goat",
        "pig",
        "sheep",
    }
    assert item["collection"] == "glw4-2020"
    back = next(x["href"] for x in item["links"] if x["rel"] == "collection")
    assert (item_path.parent / back).resolve() == (
        tmp_path / "collection.json"
    ).resolve()


@pytest.mark.parametrize(
    ("temporal", "expected"),
    [
        # a reduced-precision date is a period: nominal datetime plus the range
        (
            {"date": "2020"},
            ("2020-01-01T00:00:00Z", "2020-01-01T00:00:00Z", "2020-12-31T23:59:59Z"),
        ),
        ({"date": "2020-06-15T12:00:00Z"}, ("2020-06-15T12:00:00Z", None, None)),
        # an explicit span has no representative instant
        (
            {"start_date": "2021", "end_date": "2040"},
            (None, "2021-01-01T00:00:00Z", "2040-12-31T23:59:59Z"),
        ),
    ],
)
def test_item_datetimes(
    temporal: dict[str, str], expected: tuple[str | None, str | None, str | None]
) -> None:
    record = _templated_record(["a"], temporal)
    props = STACOutputSchema().encode_items(record)[0]["properties"]
    got = tuple(props.get(k) for k in ("datetime", "start_datetime", "end_datetime"))
    assert got == expected

    # the Item's range must agree with the Collection it belongs to
    if expected[1]:
        interval = get_schema("stac").encode(record)["extent"]["temporal"]["interval"]
        assert interval[0] == [expected[1], expected[2]]


def test_unresolved_template_token_is_rejected() -> None:
    """An unknown token expands to nothing, silently emitting an assetless Item."""
    record = _record(
        dimensions=[{"name": "scenario", "type": "other", "values": ["a"]}],
        variables=[{"name": "v", "data_type": "float32"}],
        data=[_entry("cogs", "https://example.test/", href_template="{typo}.tif")],
    )
    with pytest.raises(ValueError, match=r"token \{typo\} matches no dimension"):
        STACOutputSchema().encode_items(record)


def test_non_spatial_record_is_one_unlocated_item() -> None:
    """A Collection extent cannot say "nowhere"; an Item geometry can."""
    record = _record(
        id="household-survey",
        description="a tabular survey with no geography",
        spatial=None,
        data=[_entry("csv", "https://example.test/a.csv", media_type="text/csv")],
    )
    assert record.is_geospatial is False
    doc = get_schema("stac").encode(record)
    assert doc["type"] == "Feature"
    assert doc["geometry"] is None
    assert "bbox" not in doc  # prohibited when geometry is null
    assert list(doc["assets"]) == ["csv"]
    # the record *is* the Item, so there are no further ones
    assert STACOutputSchema().encode_items(record) == []


def test_colliding_keys_raise_rather_than_overwrite() -> None:
    """Keys overwrite silently, so a collision would drop a file."""
    url = {"url": "https://example.test/a.tif"}

    def encode(**mcf: Any) -> None:
        get_schema("stac").encode(_record(**mcf))

    with pytest.raises(ValueError, match="duplicate asset name 'd'"):
        encode(data=[{"name": "d", "locations": [url]}] * 2)

    with pytest.raises(ValueError, match="duplicate asset name 'd'"):
        encode(
            data=[{"name": "d", "locations": [url]}],
            additional_assets=[{"name": "d", "locations": [url]}],
        )

    # alternate keys are lowercased titles, so distinct titles can still collide
    with pytest.raises(ValueError, match="duplicate alternate location key"):
        encode(
            data=[
                {
                    "name": "d",
                    "locations": [
                        {**url, "title": "Primary"},
                        {**url, "title": "Mirror"},
                        {**url, "title": "mirror"},
                    ],
                }
            ]
        )

    # and template tokens are slugged, so "a b" and "a_b" both give a_b
    with pytest.raises(ValueError, match="duplicate asset key 'a_b'"):
        STACOutputSchema().encode_items(
            _templated_record(["a b", "a_b"], {"date": "2020"})
        )


def test_single_document_output(tmp_path: Path, glw4: CDHRecord) -> None:
    """A single document is refused when Items would be left behind, and fine
    when there are none. stdout is a file too, once redirected."""
    out = tmp_path / "one.json"
    with pytest.raises(ValueError, match="single document cannot carry"):
        STACOutputSchema().save(glw4, out, validate=False)
    with pytest.raises(ValueError, match="single document cannot carry"):
        STACOutputSchema().write(glw4)
    assert not out.exists()

    no_items = _record(id="zarr-only", data=[_zarr()])
    STACOutputSchema().save(no_items, out, validate=False)
    assert json.loads(out.read_text())["id"] == "zarr-only"


def test_previous_version_is_a_link_or_nothing(tmp_path: Path) -> None:
    """A predecessor is the Version extension's link; there is no field for an
    id, and the CDH extension rejects one we invent."""

    def versioned(**over: Any) -> CDHRecord:
        return _record(
            **{"id": "v2", "previous_version": "v1", "data": [_zarr()], **over}
        )

    for schema in ("stac", "ogc-records"):
        with pytest.warns(UserWarning, match="is an id, not a URL"):
            out = get_schema(schema).encode(versioned())
        assert "predecessor-version" not in [link["rel"] for link in out["links"]]
        fields = out if schema == "stac" else out["properties"]
        assert "cgiar-cdh:previous_version" not in fields

    # a URL is resolvable, so it stays a link
    out = get_schema("stac").encode(versioned(previous_version="https://e.test/v1"))
    link = next(link for link in out["links"] if link["rel"] == "predecessor-version")
    assert link["href"] == "https://e.test/v1"
    # the link's rel belongs to the Version extension, so it must be declared
    assert any("version" in uri for uri in out["stac_extensions"])


def test_deprecated_rides_on_the_version_extension() -> None:
    """The standard's `deprecated` is the extension's field, not a new one."""
    out = get_schema("stac").encode(_record(deprecated=True, data=[_zarr()]))
    assert out["deprecated"] is True
    assert any("version" in uri for uri in out["stac_extensions"])


def test_cli_reports_refusals_without_a_traceback(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An authoring problem is a message and exit 2, not a stack trace."""
    from cdh_metadata_tools.cli import run

    assert run(["generate", "tests/data/glw4-2020.yaml", "--schema", "stac"]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error: ") and "Traceback" not in err


def test_antimeridian_union_keeps_the_narrow_arc() -> None:
    """Min/max longitude drops the eastern lobe of a wrapping box."""
    fiji, nz = [177.0, -20.0, -175.0, -15.0], [166.0, -47.0, 179.0, -34.0]
    assert bbox_union([fiji]) == fiji
    assert bbox_union([fiji, nz]) == [166.0, -47.0, -175.0, -15.0]
    assert bbox_union([[-180.0, -90.0, 180.0, 90.0]]) == [-180.0, -90.0, 180.0, 90.0]


def test_antimeridian_geometry_is_split_at_180() -> None:
    """A wrapping box drawn as one ring circles the globe the long way."""
    geometry = bbox_to_polygon([[177.0, -20.0, -175.0, -15.0]])
    assert geometry["type"] == "MultiPolygon"
    lons = [x for part in geometry["coordinates"] for ring in part for x, _ in ring]
    assert min(lons) == -180.0 and max(lons) == 180.0


@pytest.mark.parametrize(
    "bbox",
    [
        [float("inf"), -90, 180, 90],
        [-190, -90, 180, 90],
        [0, 50, 10, 40],  # south > north
        [0, 0, 10],
    ],
)
def test_unusable_bbox_is_rejected(bbox: list[float]) -> None:
    with pytest.raises(ValidationError):
        CDHRecord.from_mcf({"id": "x", "spatial": {"bbox": bbox}})


@pytest.mark.parametrize("bad", ["a/b", "../etc", "my dataset", "-lead"])
def test_path_hostile_id_is_rejected(bad: str) -> None:
    """The id becomes a directory and file name under --output."""
    with pytest.raises(ValidationError):
        CDHRecord.from_mcf({"id": bad})


def test_license_other_without_a_link_warns() -> None:
    record = _record(license="proprietary")
    with pytest.warns(UserWarning, match="proprietary"):
        assert get_schema("stac").encode(record)["license"] == "other"


def test_temporal_token_splits_into_items(record: CDHRecord) -> None:
    """Time is the axis STAC search is built on, so it names Items; other cube
    axes stay asset keys within each."""
    items = STACOutputSchema().encode_items(record)
    assert [i["id"] for i in items] == [
        "cdh-example-precip-anomaly-2021",
        "cdh-example-precip-anomaly-2040",
    ]
    assert [i["properties"]["datetime"] for i in items] == [
        "2021-01-01T00:00:00Z",
        "2040-01-01T00:00:00Z",
    ]
    for item in items:
        assert set(item["assets"]) == {"ssp245", "ssp585"}
    assert (
        items[0]["assets"]["ssp245"]["href"]
        == "https://example.org/data/precip_anomaly-2021-ssp245.tif"
    )


def test_two_temporal_tokens_are_rejected() -> None:
    record = _record(
        dimensions=[
            {"name": "year", "type": "temporal", "values": ["2020"]},
            {"name": "month", "type": "temporal", "values": ["01", "02"]},
        ],
        data=[
            _entry("cogs", "https://example.test/", href_template="{year}-{month}.tif")
        ],
    )
    with pytest.raises(ValueError, match="more than one temporal dimension"):
        STACOutputSchema().encode_items(record)


def test_plain_raster_becomes_an_item() -> None:
    """Only Items are searchable, so a scene must not be a Collection asset."""
    record = _record(data=[_entry("cog")])
    items = STACOutputSchema().encode_items(record)
    assert [i["id"] for i in items] == ["x-data"]
    assert list(items[0]["assets"]) == ["cog"]
    assert "cog" not in get_schema("stac").encode(record).get("assets", {})


def test_partitioned_table_collapses_to_a_glob() -> None:
    """Hive keys are pruned by the reader, so the glob is the canonical asset;
    the files are listed after it for a client that wants just one."""
    record = _record(
        dimensions=[{"name": "crop", "type": "crop", "values": ["whea", "rice"]}],
        data=[
            _entry(
                "yields",
                "https://example.test/",
                href_template="crop={crop}/part.parquet",
                media_type="application/vnd.apache.parquet",
            )
        ],
    )
    assets = get_schema("stac").encode(record)["assets"]
    assert list(assets) == ["yields", "yields_whea", "yields_rice"]
    assert assets["yields"]["href"].endswith("crop=*/part.parquet")
    assert assets["yields_whea"]["cgiar-cdh:partition"] == {"crop": "whea"}
    # a table is not a scene
    assert STACOutputSchema().encode_items(record) == []


def test_item_carries_partition_coverage_and_facets(glw4: CDHRecord) -> None:
    """Item properties are the stac-geoparquet columns, so what is filtered on
    has to live there rather than on the Collection."""
    props = STACOutputSchema().encode_items(glw4)[0]["properties"]
    assert props["cgiar-cdh:partition"] == {
        "species": ["buffalo", "cattle", "chicken", "goat", "pig", "sheep"]
    }
    assert props["cgiar-cdh:resource_type"] == glw4.resource_type
    assert props["cgiar-cdh:domain"] == ["agricultural-production"]


def test_peer_templated_entries_are_named_symmetrically() -> None:
    """Two templated entries are peers, so neither gets to be the bare one."""
    record = _record(
        dimensions=[{"name": "crop", "type": "crop", "values": ["whea", "rice"]}],
        data=[
            _entry(name, "https://example.test/", href_template=f"{name}-{{crop}}.tif")
            for name in ("yield", "area")
        ],
    )
    items = STACOutputSchema().encode_items(record)
    # one dataset, so one Item - the record carries a single bbox, crs and time
    assert len(items) == 1
    assert list(items[0]["assets"]) == [
        "yield_whea",
        "yield_rice",
        "area_whea",
        "area_rice",
    ]


def test_additional_assets_never_become_items() -> None:
    """A mask rides with the record, so it stays visible on the Collection."""
    record = _record(
        data=[_entry("cog")],
        additional_assets=[
            _entry("cloud-mask", "https://example.test/mask.tif", roles=["mask"])
        ],
    )
    assert list(get_schema("stac").encode(record)["assets"]) == ["cloud-mask"]
    assert list(STACOutputSchema().encode_items(record)[0]["assets"]) == ["cog"]


def test_info_warns_where_routing_is_silent() -> None:
    """The encoder routes on media type, so an unstated one is invisible."""
    untyped = _record(data=[{"name": "cog", "locations": [{"url": "https://e/a.tif"}]}])
    assert any("no media_type" in w for w in build_report(untyped)["warnings"])

    peers = _record(
        dimensions=[
            {"name": "crop", "type": "crop", "values": ["whea"]},
            {"name": "month", "type": "other", "values": ["01"]},
        ],
        data=[
            _entry("yield", "https://e/", href_template="y-{crop}.tif"),
            _entry("precip", "https://e/", href_template="p-{month}.tif"),
        ],
    )
    warns = build_report(peers)["warnings"]
    assert any("templated raster entries" in w for w in warns)
    assert any("disjoint axes" in w for w in warns)


@pytest.mark.parametrize("name", sorted(RECORDS))
def test_shipped_records_have_no_routing_warnings(name: str) -> None:
    record = CDHRecord.from_mcf(read_mcf(RECORDS[name]))
    noisy = [
        w
        for w in build_report(record)["warnings"]
        if "media_type" in w or "templated raster" in w or "disjoint" in w
    ]
    assert noisy == []


def test_expansion_carries_the_suffix_into_alternates() -> None:
    """An alternate is the same file elsewhere, so it expands with the primary."""
    record = _record(
        dimensions=[{"name": "crop", "type": "crop", "values": ["whea"]}],
        data=[
            {
                "name": "yields",
                "locations": [
                    {"url": "https://example.test/", "title": "HTTPS"},
                    {"url": "s3://b/", "title": "S3"},
                ],
                "href_template": "crop={crop}/part.parquet",
                "media_type": "application/vnd.apache.parquet",
                "file_size": 100,
            }
        ],
    )
    assets = get_schema("stac").encode(record)["assets"]
    assert (
        assets["yields_whea"]["alternate"]["s3"]["href"]
        == "s3://b/crop=whea/part.parquet"
    )
    assert assets["yields"]["alternate"]["s3"]["href"] == "s3://b/crop=*/part.parquet"
    # a size describes one file, so an expansion must not claim the set's
    assert "file:size" not in assets["yields_whea"]


def test_validate_checks_the_schema_by_default(tmp_path: Path) -> None:
    """It returned [] whenever no schema was passed, so `validate` exited 0 on
    anything. A local copy is the offline path, not an opt-in to checking."""
    from cdh_metadata_tools.validation import (
        CDH_SCHEMA_URL,
        CDH_SCHEMA_VERSION,
        validate_record,
    )

    assert CDH_SCHEMA_VERSION in CDH_SCHEMA_URL
    schema = tmp_path / "profile.json"
    schema.write_text(json.dumps({"type": "object", "required": ["license"]}))
    assert validate_record({"license": "CC-BY-4.0"}, schema) == []
    assert validate_record({}, schema) == ["<root>: 'license' is a required property"]


def test_z_dimension_is_a_spatial_axis() -> None:
    """Datacube has no `z` type; the standard says a vertical axis is spatial."""
    record = _record(
        dimensions=[{"name": "depth", "type": "z", "values": [0, 10], "unit": "m"}],
        data=[_zarr()],
    )
    depth = get_schema("stac").encode(record)["cube:dimensions"]["depth"]
    assert depth == {"type": "spatial", "axis": "z", "values": [0, 10], "unit": "m"}


def test_series_funding_geography_and_joins_are_carried() -> None:
    """All four have a defined home in the extension; none was being filled."""
    record = _record(
        spatial={"bbox": [0, 0, 1, 1], "crs": "EPSG:4326", "geography": ["kenya"]},
        series={"name": "MapSPAM", "url": "https://mapspam.info"},
        funding=[{"name": "CGIAR Trust Fund"}],
        joins=[
            {
                "target": "https://cdh.example/gaul-2015",
                "left_fields": ["admin2"],
                "right_fields": ["adm2_code"],
            },
            # a bare id has no href, so it cannot become a link
            {"target": "gaul-2015", "left_fields": ["a"], "right_fields": ["b"]},
        ],
        data=[_zarr()],
    )
    with pytest.warns(UserWarning, match="join target"):
        col = get_schema("stac").encode(record)
    assert col["cgiar-cdh:geography"] == ["kenya"]
    assert col["cgiar-cdh:series"] == {"name": "MapSPAM", "url": "https://mapspam.info"}
    assert col["cgiar-cdh:funding"] == [{"name": "CGIAR Trust Fund"}]
    joins = [link for link in col["links"] if "cgiar-cdh:left_fields" in link]
    assert len(joins) == 1
    assert joins[0]["href"] == "https://cdh.example/gaul-2015"


def test_related_publications_become_sci_publications(glw4: CDHRecord) -> None:
    """The sci extension already has a home for related works."""
    col = get_schema("stac").encode(glw4)
    # a publication with only a doi must not carry a null citation
    assert col["sci:publications"] == [{"doi": "10.1371/journal.pone.0133381"}]

    both = _record(
        related_publications=[
            {
                "doi": "10.1234/abc",
                "citation": {"authors": ["Doe J"], "date": "2020", "title": "A paper"},
            }
        ],
        data=[_zarr()],
    )
    assert get_schema("stac").encode(both)["sci:publications"] == [
        {"doi": "10.1234/abc", "citation": "Doe J. (2020). A paper"}
    ]


def test_table_columns_land_where_the_tables_are() -> None:
    """Columns describe the whole resource only when all of it is a table;
    alongside a store they describe just that asset."""
    parquet = _entry(
        "t", "https://e/a.parquet", media_type="application/vnd.apache.parquet"
    )
    fields = {
        "spatial": {
            "bbox": [0, 0, 1, 1],
            "crs": "EPSG:4326",
            "geometry_column": "geom",
        },
        "dimensions": [{"name": "crop", "type": "crop", "values": ["whea"]}],
        "variables": [
            {"name": "yield", "description": "Yield", "data_type": "float32"}
        ],
    }
    expected = [
        {"name": "crop"},
        {"name": "yield", "description": "Yield", "type": "float32"},
    ]

    only = get_schema("stac").encode(_record(**fields, data=[parquet]))
    assert only["table:columns"] == expected
    assert only["table:primary_geometry"] == "geom"

    mixed = get_schema("stac").encode(_record(**fields, data=[parquet, _zarr()]))
    assert "table:columns" not in mixed
    assert mixed["assets"]["t"]["table:columns"] == expected
    assert "table:columns" not in mixed["assets"]["zarr"]


def test_disjoint_boxes_are_drawn_not_unioned() -> None:
    """Drawing the union would claim the gap between the boxes, which no data
    covers; bbox stays the union because RFC 7946 defines it that way."""
    record = _record(
        spatial={"bbox": [[0, 0, 10, 10], [50, 40, 60, 50]], "crs": "EPSG:4326"},
        data=[_entry("cog")],
    )
    item = STACOutputSchema().encode_items(record)[0]
    assert item["bbox"] == [0, 0, 60, 50]
    assert item["geometry"]["type"] == "MultiPolygon"
    assert len(item["geometry"]["coordinates"]) == 2
    # a single box is still a plain Polygon
    one = _record(spatial={"bbox": [0, 0, 10, 10]}, data=[_entry("cog")])
    assert STACOutputSchema().encode_items(one)[0]["geometry"]["type"] == "Polygon"
