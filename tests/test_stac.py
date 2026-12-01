import json

import pytest
import rustac
import yaml

from cdh_metadata_tools.targets import convert
from cdh_metadata_tools.targets.stac import catalog, to_collection
from cdh_metadata_tools.targets.stac.items import to_items
from cdh_metadata_tools.targets.stac.template import axis_values, expand
from cdh_metadata_tools.validation import FetchError


def build(*args, **kwargs):
    """The catalog builder without the STAC schema check, which needs the network."""
    return catalog.build(*args, validate=False, **kwargs)


DAILY: dict = {
    "name": "time",
    "type": "temporal",
    "extent": ["2020-12-30", "2021-01-02"],
    "step": "P1D",
}
GRID: dict = {"name": "cell", "type": "xy", "step": 0.5, "unit": "degree"}
RAIN: dict = {
    "name": "rain",
    "unit": "mm",
    "data_type": "float32",
    "nodata": float("nan"),
}
CROP: dict = {
    "name": "crop",
    "type": "crop",
    "values": ["maiz", "rice"],
    "data_type": "string",
}

RECORD: dict = {
    "cdh_schema_version": "v0.5.0",
    "id": "demo",
    "title": "Demo",
    "description": "A demo record",
    "license": "CC-BY-4.0",
    "version": "1",
    "resource_type": "dataset",
    "keywords": ["demo"],
    "created": "2026-01-15",
    "updated": "2026-02-01",
    "access": "public",
    "doi": "10.1234/demo",
    "contact": [
        {"organization": "Org", "roles": ["licensor", "producer"]},
        {"name": "A Person", "organization": "Org", "roles": ["maintainer"]},
    ],
    "spatial": {"bbox": [-10, -5, 10, 5], "geography": ["africa"]},
    "temporal": {"start_date": "2020-02", "end_date": "2021"},
    "structures": [
        {"name": "daily", "dimensions": [GRID, DAILY], "variables": [RAIN]},
        {
            "name": "crops",
            "dimensions": [CROP],
            "variables": [
                {"name": "area"},
                {"name": "yield", "description": "Crop yield"},
            ],
        },
    ],
    "data": [
        {"name": "store", "locations": [{"url": "https://example.org/a.zarr"}]},
        {
            "name": "days",
            "structures": ["daily"],
            "locations": [{"url": "https://example.org/d/"}],
            "href_template": "{time:%Y}/{variable}.{time:%Y.%m.%d}.tif",
        },
        {
            "name": "maps",
            "structures": ["crops"],
            "locations": [{"url": "https://example.org/m/"}],
            "href_template": "{crop}_{variable}.tif",
            "spatial": {"bbox": [0, 0, 5, 5], "geography": ["kenya"]},
        },
    ],
}


def items_of(record, tmp_path):
    return {item.id: item.to_dict() for item in to_items(record, tmp_path)}


def test_collection():
    out = convert(RECORD)
    assert out["extent"]["spatial"]["bbox"] == [[-10, -5, 10, 5]]
    assert out["extent"]["temporal"]["interval"] == [
        ["2020-02-01T00:00:00Z", "2021-12-31T23:59:59Z"]
    ]
    assert out["cgiar-cdh:geography"] == ["africa"]
    assert out["sci:doi"] == "10.1234/demo"
    assert [p["name"] for p in out["providers"]] == ["Org"]
    assert list(out["assets"]) == ["store"]
    # An asset is titled with its entry's name
    assert out["assets"]["store"]["title"] == "store"
    assert out["item_assets"]["days"]["title"] == "days"


def test_a_record_of_another_release_is_flagged(caplog):
    convert(RECORD | {"cdh_schema_version": "v0.6.0"})
    assert "demo is v0.6.0, and this tool maps v0.5.0" in caplog.text
    caplog.clear()
    # A patch release changes no field
    convert(RECORD | {"cdh_schema_version": "v0.5.3"})
    assert caplog.text == ""


def test_contacts_of_one_organization_are_one_provider():
    contacts = [
        {"name": "A", "organization": "Org", "roles": ["producer", "maintainer"]},
        {"name": "B", "organization": "Org", "roles": ["producer"]},
        {"organization": "Org", "roles": ["licensor"], "url": "https://org.example"},
    ]
    assert convert(RECORD | {"contact": contacts})["providers"] == [
        {"name": "Org", "roles": ["producer", "licensor"], "url": "https://org.example"}
    ]


def test_every_contact_is_carried_in_full():
    person = {
        "name": "A Person",
        "organization": "Org",
        "roles": ["maintainer"],
        "email": "a@org.example",
        "orcid": "https://orcid.org/0000-0002-1825-0097",
    }
    org = {"organization": "Org", "roles": ["licensor"], "url": "https://org.example"}
    out = convert(RECORD | {"contact": [person, org]})
    assert any("contacts" in uri for uri in out["stac_extensions"])
    assert out["contacts"] == [
        {
            "name": "A Person",
            "organization": "Org",
            "roles": ["maintainer"],
            "identifier": "https://orcid.org/0000-0002-1825-0097",
            "emails": [{"value": "a@org.example"}],
        },
        {
            "name": "Org",
            "organization": "Org",
            "roles": ["licensor"],
            "links": [
                {"href": "https://org.example", "rel": "about", "type": "text/html"}
            ],
        },
    ]
    # Only the organization with a provider role is a provider
    assert [p["roles"] for p in out["providers"]] == [["licensor"]]


def test_themes_group_concepts_by_vocabulary():
    vocab = "https://cgiar-climate-data-hub.github.io/cdh-metadata-standard/vocab"
    agrovoc = "https://agrovoc.fao.org/"
    record = RECORD | {
        "cdh": {"domain": ["soil", "climate"]},
        "commodities": ["cereals"],
        "keywords": [
            "free text",
            {
                "term": "soil pH",
                "scheme": agrovoc,
                "uri": "http://aims.fao.org/c_34901",
            },
            {"term": "unlinked"},
        ],
    }
    out = convert(record)
    assert any("themes" in uri for uri in out["stac_extensions"])
    assert out["themes"] == [
        {
            "scheme": f"{vocab}/domain.json",
            "concepts": [{"id": "soil"}, {"id": "climate"}],
        },
        {"scheme": f"{vocab}/commodity.json", "concepts": [{"id": "cereals"}]},
        {
            "scheme": agrovoc,
            "concepts": [{"id": "soil pH", "url": "http://aims.fao.org/c_34901"}],
        },
    ]
    # Every keyword still reads as plain text
    assert out["keywords"] == ["free text", "soil pH", "unlinked"]
    assert "themes" not in convert(RECORD)


def test_datacube_fields_describe_grids_only():
    out = convert(RECORD)
    days = out["item_assets"]["days"]
    assert list(days["cube:dimensions"]) == ["x", "y", "time"]
    assert days["cube:dimensions"]["x"] == {
        "type": "spatial",
        "axis": "x",
        "extent": [-10, 10],
        "step": 0.5,
        "unit": "degree",
    }
    assert days["cube:dimensions"]["time"]["extent"] == [
        "2020-12-30T00:00:00Z",
        "2021-01-02T23:59:59Z",
    ]
    assert days["cube:variables"]["rain"] == {
        "dimensions": ["x", "y", "time"],
        "type": "data",
        "unit": "mm",
        "data_type": "float32",
        "nodata": "nan",
    }
    # `store` holds both structures. One is gridded, so both are described as a datacube
    assert list(out["assets"]["store"]["cube:variables"]) == ["rain", "area", "yield"]


def test_table_fields_describe_entries_without_a_grid():
    structure = RECORD["structures"][1] | {"geometry_column": "geom"}
    maps = convert(RECORD | {"structures": [RECORD["structures"][0], structure]})[
        "item_assets"
    ]["maps"]
    assert "cube:dimensions" not in maps
    assert maps["table:columns"] == [
        {"name": "crop", "type": "string"},
        {"name": "area"},
        {"name": "yield", "description": "Crop yield"},
    ]
    assert maps["table:primary_geometry"] == "geom"


def test_crs_code_goes_on_data_assets_and_items(tmp_path):
    record = RECORD | {"spatial": RECORD["spatial"] | {"crs": "ESRI:54052"}}
    out = convert(record)
    assert out["assets"]["store"]["proj:code"] == "ESRI:54052"
    assert out["item_assets"]["days"]["proj:code"] == "ESRI:54052"
    assert items_of(record, tmp_path)["demo-maps"]["properties"]["proj:code"] == (
        "ESRI:54052"
    )
    # A WKT or PROJ string is not a code
    wkt = RECORD | {"spatial": RECORD["spatial"] | {"crs": 'PROJCRS["x"]'}}
    assert "proj:code" not in convert(wkt)["assets"]["store"]


def test_file_size_is_whole_bytes(tmp_path):
    store, days, maps = RECORD["data"]
    guide = GUIDE | {"file_size": 2048}
    record = RECORD | {
        "data": [store | {"file_size": "31.1 MB"}, days, maps | {"file_size": "5 KB"}],
        "additional_assets": [guide],
    }
    out = convert(record)
    assert out["assets"]["store"]["file:size"] == 31_100_000
    assert out["assets"]["guide"]["file:size"] == 2048
    # On a templated entry the size is that of one file
    maps_item = items_of(record, tmp_path)["demo-maps"]
    assert maps_item["assets"]["rice-yield"]["file:size"] == 5000


def test_raster_files_carry_band_fields(tmp_path):
    tiff = {"media_type": "image/tiff; application=geotiff"}
    store, days, maps = RECORD["data"]
    record = RECORD | {
        "data": [store | tiff | {"structures": ["crops"]}, days | tiff, maps | tiff]
    }
    # A file holding one variable states its fields on the asset
    day = items_of(record, tmp_path)["demo-days-2020-12-31-rain"]["assets"]["days"]
    assert (day["unit"], day["data_type"], day["nodata"]) == ("mm", "float32", "nan")
    assert "bands" not in day
    # A file holding several variables has one band each
    assert convert(record)["assets"]["store"]["bands"] == [
        {"name": "area"},
        {"name": "yield", "description": "Crop yield"},
    ]
    # Only rasters: a Zarr store states the same in cube:variables
    assert "bands" not in convert(RECORD)["assets"]["store"]


def test_integer_categories_become_classes(tmp_path):
    cover = {
        "name": "cover",
        "data_type": "uint8",
        "categories": [
            {"value": 10, "label": "Tree cover", "description": "Trees"},
            {"value": 95, "label": "Mangroves (côtier)"},
        ],
    }
    structure = {"name": "land", "dimensions": [GRID], "variables": [cover]}
    entry = {
        "name": "map",
        "structures": ["land"],
        "media_type": "image/tiff",
        "locations": [{"url": "https://example.org/cover.tif"}],
    }
    out = convert(RECORD | {"structures": [structure], "data": [entry]})
    assert any("classification" in uri for uri in out["stac_extensions"])
    assert out["assets"]["map"]["classification:classes"] == [
        {
            "value": 10,
            "name": "Tree_cover",
            "title": "Tree cover",
            "description": "Trees",
        },
        {"value": 95, "name": "Mangroves_cotier", "title": "Mangroves (côtier)"},
    ]
    # String codes are not pixel classes
    text = cover | {"categories": [{"value": "a", "label": "A"}]}
    out = convert(
        RECORD | {"structures": [structure | {"variables": [text]}], "data": [entry]}
    )
    assert "classification:classes" not in out["assets"]["map"]


def test_citation_and_publications():
    citation = {
        "authors": [{"family": "You", "given": "L."}, {"organization": "IFPRI"}],
        "date": "2014",
        "publisher": "Agricultural Systems",
    }
    record = RECORD | {
        "citation": citation,
        "related_publications": [
            {"doi": "10.1/paper"},
            {"citation": citation | {"title": "From census to grid."}},
        ],
    }
    out = convert(record)
    # The record's own title stands in when the citation has none
    assert out["sci:citation"] == "You, L.; IFPRI (2014). Demo. Agricultural Systems"
    assert out["sci:publications"] == [
        {"doi": "10.1/paper"},
        {
            "citation": "You, L.; IFPRI (2014). From census to grid. Agricultural Systems"
        },
    ]
    assert "sci:citation" not in convert(RECORD)


def test_version_and_deprecated():
    out = convert(RECORD | {"version": 2, "deprecated": True})
    assert (out["version"], out["deprecated"]) == ("2", True)
    assert "deprecated" not in convert(RECORD | {"version": "v1"})


def test_additional_links_with_a_url_are_carried():
    links = [
        {
            "rel": "about",
            "url": "https://example.org",
            "title": "Site",
            "description": "Why",
        },
        {"rel": "related", "id": "other-record", "title": "Another record"},
    ]
    out = convert(RECORD | {"additional_links": links})
    assert [link for link in out["links"] if link["rel"] in ("about", "related")] == [
        {
            "rel": "about",
            "href": "https://example.org",
            "title": "Site",
            "description": "Why",
        }
    ]


def test_other_locations_become_alternates(tmp_path):
    def mirrored(entry):
        url = entry["locations"][0]["url"]
        mirrors = [
            {"url": url.replace("https://example.org", "s3://bucket"), "title": "S3"},
            {"url": url.replace("https://example.org", "gs://bucket")},
        ]
        return entry | {"locations": entry["locations"] + mirrors}

    record = RECORD | {"data": [mirrored(entry) for entry in RECORD["data"]]}
    out = convert(record)
    assert any("alternate-assets" in uri for uri in out["stac_extensions"])
    assert out["assets"]["store"]["alternate"] == {
        "s3": {"href": "s3://bucket/a.zarr", "title": "S3"},
        "alt-2": {"href": "gs://bucket/a.zarr"},
    }
    # Each file of a templated entry sits at the same path under every location
    maps = items_of(record, tmp_path)["demo-maps"]
    assert any("alternate-assets" in uri for uri in maps["stac_extensions"])
    assert maps["assets"]["rice-yield"]["alternate"]["s3"] == {
        "href": "s3://bucket/m/rice_yield.tif",
        "title": "S3",
    }
    assert "alternate" not in convert(RECORD)["assets"]["store"]


def test_processing_steps_and_provenance_links():
    steps = [
        {
            "id": "source",
            "description": "Original release.",
            "date": "2026-04-22",
            "code": {"url": "https://github.com/org/model", "version": "v1"},
            "derived_from": [
                {
                    "url": "https://example.org/src",
                    "title": "Source",
                    "version": "v2r2",
                },
                {"id": "another-record"},
            ],
        },
        {"id": "optimize", "description": "Rewritten as Zarr.", "date": "2026-07-07"},
        {
            "id": "tile",
            "description": "Cut into tiles.",
            "code": {"url": "https://x.org/t"},
        },
    ]
    store, days, maps = RECORD["data"]
    record = RECORD | {
        "processing": steps,
        "data": [
            store | {"processing_steps": ["source", "optimize"]},
            days | {"processing_steps": ["source", "optimize", "tile"]},
            maps | {"processing_steps": ["source"]},
        ],
    }
    out = convert(record)
    assert any("processing" in uri for uri in out["stac_extensions"])
    # The source step describes the whole record, on its producer
    assert out["providers"][0] | {"roles": 0} == {
        "name": "Org",
        "roles": 0,
        "processing:lineage": "Original release.",
        "processing:datetime": "2026-04-22T00:00:00Z",
        "processing:software": {"model": "v1"},
    }
    # A record cannot say which producer did the step, so each one gets it
    contacts = [
        {"organization": "Owner", "roles": ["licensor", "producer"]},
        {"organization": "Maker", "roles": ["producer"]},
        {"organization": "Host", "roles": ["host"]},
    ]
    providers = convert(record | {"contact": contacts})["providers"]
    assert [p["name"] for p in providers if "processing:lineage" in p] == [
        "Owner",
        "Maker",
    ]
    # Later steps go on the assets that name them
    store = out["assets"]["store"]
    assert store["processing:lineage"] == "Rewritten as Zarr."
    assert store["processing:datetime"] == "2026-07-07T00:00:00Z"
    days = out["item_assets"]["days"]
    assert days["processing:lineage"] == "Rewritten as Zarr.\n\nCut into tiles."
    assert "processing:lineage" not in out["item_assets"]["maps"]
    links = [link for link in out["links"] if link["rel"] != "cite-as"]
    assert links == [
        {
            "rel": "processing-expression",
            "href": "https://github.com/org/model",
            "cgiar-cdh:code_version": "v1",
        },
        {
            "rel": "derived_from",
            "href": "https://example.org/src",
            "title": "Source",
            "cgiar-cdh:source_version": "v2r2",
        },
        {"rel": "processing-expression", "href": "https://x.org/t"},
    ]


def test_open_ended_period():
    out = convert(RECORD | {"temporal": {"start_date": "2024-02", "end_date": None}})
    assert out["extent"]["temporal"]["interval"] == [["2024-02-01T00:00:00Z", None]]


def test_no_bbox_is_rejected():
    with pytest.raises(ValueError, match="no spatial.bbox"):
        convert(RECORD | {"spatial": {"geography": ["world"]}})


def test_axis_values_from_extent_and_step():
    assert axis_values(DAILY) == [
        "2020-12-30",
        "2020-12-31",
        "2021-01-01",
        "2021-01-02",
    ]
    monthly = {
        "name": "t",
        "type": "temporal",
        "extent": ["2020-11", "2021-02"],
        "step": "P1M",
    }
    assert axis_values(monthly) == ["2020-11", "2020-12", "2021-01", "2021-02"]
    decades = {
        "name": "t",
        "type": "temporal",
        "extent": ["1990", "2010"],
        "step": "P10Y",
    }
    assert axis_values(decades) == ["1990", "2000", "2010"]


def test_coarse_date_format_groups_values_into_one_file():
    files = expand("{time:%Y}.parquet", [RECORD["structures"][0]])
    assert [(key, path) for key, path, _ in files] == [
        ("2020", "2020.parquet"),
        ("2021", "2021.parquet"),
    ]
    assert files[0][2] == {"time": ["2020-12-30", "2020-12-31"]}


def test_time_axis_gives_one_item_per_file(tmp_path):
    items = items_of(RECORD, tmp_path)
    day = items["demo-days-2020-12-31-rain"]
    assert day["properties"]["datetime"] is None
    assert day["properties"]["start_datetime"] == "2020-12-31T00:00:00Z"
    assert day["properties"]["end_datetime"] == "2020-12-31T23:59:59Z"
    partition = {"time": ["2020-12-31"], "variable": ["rain"]}
    assert day["properties"]["cgiar-cdh:partition"] == partition
    assert day["bbox"] == [-10, -5, 10, 5]
    asset = day["assets"]["days"]
    assert asset["href"] == "https://example.org/d/2020/rain.2020.12.31.tif"
    assert "cgiar-cdh:partition" not in asset
    assert len([i for i in items if i.startswith("demo-days-")]) == 4


def test_files_nothing_dates_are_collection_assets(tmp_path):
    record = {key: value for key, value in RECORD.items() if key != "temporal"}
    out = convert(record)
    # `maps` is split on crop and variable only, and the record has no time to give an Item
    assert list(out["assets"]) == [
        "store",
        "maps-maiz-area",
        "maps-maiz-yield",
        "maps-rice-area",
        "maps-rice-yield",
    ]
    rice = out["assets"]["maps-rice-yield"]
    assert rice["href"] == "https://example.org/m/rice_yield.tif"
    # `days` is split on a time axis, so its files date themselves and stay Items
    assert list(out["item_assets"]) == ["days"]
    items = items_of(record, tmp_path)
    assert len(items) == 4 and all(item.startswith("demo-days-") for item in items)


def test_other_axes_stay_in_one_item(tmp_path):
    maps = items_of(RECORD, tmp_path)["demo-maps"]
    assert list(maps["assets"]) == [
        "maiz-area",
        "maiz-yield",
        "rice-area",
        "rice-yield",
    ]
    assert (
        maps["assets"]["rice-yield"]["href"] == "https://example.org/m/rice_yield.tif"
    )
    position = {"crop": "rice", "variable": "yield"}
    assert maps["assets"]["rice-yield"]["cgiar-cdh:partition"] == position
    assert maps["properties"]["cgiar-cdh:partition"] == {
        "crop": ["maiz", "rice"],
        "variable": ["area", "yield"],
    }
    # The entry's own footprint replaces the record's, and the record's dates apply
    assert maps["bbox"] == [0, 0, 5, 5]
    assert maps["properties"]["cgiar-cdh:geography"] == ["kenya"]
    assert maps["properties"]["start_datetime"] == "2020-02-01T00:00:00Z"


def inventory_record(url):
    """RECORD with one data entry whose files are listed in a cdh-inventory at `url`."""
    entry = {
        "name": "days",
        "structures": ["daily"],
        "locations": [{"url": "https://example.org/d/"}],
        "file_index": [{"format": "cdh-inventory", "locations": [{"url": url}]}],
    }
    return RECORD | {"data": [entry]}


def test_inventory_rows_become_items(tmp_path):
    (tmp_path / "files.csv").write_text(
        "href,variable,time\n"
        "https://example.org/d/x/rain_a.tif,rain,2020-12-30\n"
        "https://example.org/d/x/rain_b.tif,rain,2020-12-30\n"
    )
    record = inventory_record("./files.csv")
    assert list(items_of(record, tmp_path)) == [
        "demo-days-x-rain_a",
        "demo-days-x-rain_b",
    ]
    assert list(to_collection(record).assets) == ["days-cdh-inventory"]


def test_templated_index_gives_one_asset_per_slice():
    index = {
        "format": "stac-geoparquet",
        "href_template": "{crop}.parquet",
        "media_type": "application/vnd.apache.parquet",
        "locations": [{"url": "https://example.org/idx/"}],
    }
    entry = {"name": "tiles", "structures": ["crops"], "file_index": [index]}
    assets = convert(RECORD | {"data": [entry]})["assets"]
    assert list(assets) == ["tiles-stac-geoparquet-maiz", "tiles-stac-geoparquet-rice"]
    rice = assets["tiles-stac-geoparquet-rice"]
    assert rice["href"] == "https://example.org/idx/rice.parquet"
    # A STAC GeoParquet file holds Items, so each one is also an `items` link
    out = convert(RECORD | {"data": [entry]})
    assert [link for link in out["links"] if link["rel"] == "items"] == [
        {
            "rel": "items",
            "href": f"https://example.org/idx/{crop}.parquet",
            "type": "application/vnd.apache.parquet",
            "title": "stac-geoparquet",
        }
        for crop in ("maiz", "rice")
    ]
    vrt = index | {"format": "vrt"}
    out = convert(RECORD | {"data": [entry | {"file_index": [vrt]}]})
    assert "items" not in [link["rel"] for link in out["links"]]


def test_unreadable_inventory(tmp_path, monkeypatch, caplog):
    # A missing file beside the record is the record's fault: the entry is skipped
    assert to_items(inventory_record("./missing.csv"), tmp_path) == []
    assert "cannot read inventory ./missing.csv" in caplog.text

    # A failed download may be the network: the build stops
    def offline(url, timeout):
        raise TimeoutError("timed out")

    monkeypatch.setattr("cdh_metadata_tools.targets.stac.items.urlopen", offline)
    with pytest.raises(
        FetchError, match="demo: data entry 'days': cannot read inventory"
    ):
        to_items(inventory_record("https://example.org/files.csv"), tmp_path)


def test_entry_that_cannot_expand_is_skipped(tmp_path, caplog):
    entry = RECORD["data"][1] | {"href_template": "{nope}.tif"}
    assert items_of(RECORD | {"data": [entry]}, tmp_path) == {}
    assert "not a dimension" in caplog.text


GUIDE = {"name": "guide", "roles": ["metadata"], "locations": [{"url": "./guide.md"}]}


@pytest.fixture(autouse=True)
def offline_schema(monkeypatch):
    """The test records are partial, and the real schema needs the network."""
    monkeypatch.setattr(
        "cdh_metadata_tools.validation.load_schema", lambda version, path=None: {}
    )


def write_record(records, record_id, **changes):
    """Write RECORD under a new id, with a side file that it points at."""
    folder = records / record_id
    folder.mkdir(parents=True, exist_ok=True)
    record = RECORD | {"id": record_id, "additional_assets": [GUIDE]} | changes
    (folder / f"{record_id}.yaml").write_text(yaml.safe_dump(record))
    (folder / "guide.md").write_text("read me")
    return folder


def read(path):
    return json.loads(path.read_text())


def links_of(path):
    return {link["rel"]: link["href"] for link in read(path)["links"]}


def test_build_makes_the_output_match_the_records(tmp_path):
    records, out = tmp_path / "records", tmp_path / "out"
    write_record(records, "a")
    write_record(records, "b")
    assert build(records, out, "https://x.org") == ["a", "b"]
    assert (out / "a" / "items" / "a-maps.json").exists()
    (out / "notes").mkdir()

    # A file lost from the output comes back, because every run rebuilds everything
    (out / "a" / "collection.json").unlink()
    write_record(records, "b", title="Changed")
    assert build(records, out, "https://x.org") == ["a", "b"]
    assert (out / "a" / "collection.json").exists()
    assert read(out / "b" / "collection.json")["title"] == "Changed"

    # A deleted record's collection goes. A folder that is not a collection stays
    (records / "a" / "a.yaml").unlink()
    assert build(records, out, "https://x.org") == ["b"]
    assert not (out / "a").exists()
    assert (out / "notes").exists()
    children = [
        link["href"]
        for link in read(out / "catalog.json")["links"]
        if link["rel"] == "child"
    ]
    assert children == ["./b/collection.json"]


def test_many_items_are_written_as_one_geoparquet_file(tmp_path, monkeypatch):
    monkeypatch.setattr("cdh_metadata_tools.targets.stac.catalog.PARQUET_OVER", 3)
    # An output folder given with `..` in it, as `../out` would be
    out = tmp_path / "records" / ".." / "out"
    # Two variables whose fill values differ in type: NaN, spelled "nan" in JSON, and -9999
    temp = {"name": "temp", "data_type": "int16", "nodata": -9999}
    daily = RECORD["structures"][0] | {"variables": [RAIN, temp]}
    days = RECORD["data"][1] | {"media_type": "image/tiff"}
    write_record(tmp_path / "records", "a", structures=[daily], data=[days])
    build(tmp_path / "records", out, "https://x.org")

    # 4 days x 2 variables: one file stands in for the items folder and its links
    assert not (out / "a" / "items").exists()
    links = read(out / "a" / "collection.json")["links"]
    assert "item" not in [link["rel"] for link in links]
    assert [link for link in links if link["rel"] == "items"] == [
        {
            "rel": "items",
            "href": "./items.parquet",
            "type": "application/vnd.apache.parquet",
            "title": "STAC GeoParquet of this collection's Items",
        }
    ]
    assert read(out / "a" / "collection.json")["assets"]["stac-geoparquet"] == {
        "href": "./items.parquet",
        "type": "application/vnd.apache.parquet",
        "title": "STAC GeoParquet of this collection's Items",
        "roles": ["file_index"],
    }
    parquet = (out / "a" / "items.parquet").resolve()
    items = rustac.read_sync(str(parquet))["features"]
    assert len(items) == 8
    assert {item["collection"] for item in items} == {"a"}
    fills = {item["id"]: item["assets"]["days"].get("nodata") for item in items}
    assert fills["a-days-2020-12-31-temp"] == -9999
    # The file cannot hold a NaN fill value. The Collection still states it
    assert fills["a-days-2020-12-31-rain"] is None
    variables = read(out / "a" / "collection.json")["item_assets"]["days"][
        "cube:variables"
    ]
    assert variables["rain"]["nodata"] == "nan"


def test_a_folder_with_no_records_is_an_error(tmp_path):
    with pytest.raises(ValueError, match="no records found"):
        build(tmp_path / "missing", tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_root_catalog_comes_from_a_template(tmp_path):
    write_record(tmp_path / "records", "a")
    template = {
        "type": "Catalog",
        "stac_version": "1.1.0",
        "id": "mine",
        "title": "My catalog",
        "description": "Mine",
        "links": [
            {
                "rel": "related",
                "href": "https://example.org/all",
                "title": "All datasets",
            },
            {"rel": "child", "href": "https://example.org/stale/collection.json"},
        ],
    }
    (tmp_path / "catalog.json").write_text(json.dumps(template))

    build(
        tmp_path / "records",
        tmp_path / "out",
        "https://x.org",
        catalog=tmp_path / "catalog.json",
    )

    root = read(tmp_path / "out" / "catalog.json")
    assert (root["id"], root["title"]) == ("mine", "My catalog")
    links = {(link["rel"], link["href"]) for link in root["links"]}
    assert ("related", "https://example.org/all") in links
    assert ("child", "./a/collection.json") in links
    assert ("child", "https://example.org/stale/collection.json") not in links


def test_only_referenced_side_files_are_published(tmp_path):
    records, out = tmp_path / "records", tmp_path / "out"
    (write_record(records, "a") / "stray.txt").write_text("not referenced")

    assert build(records, out, "https://x.org") == ["a"]
    assert (out / "a" / "guide.md").read_text() == "read me"
    assert not (out / "a" / "stray.txt").exists()


def test_a_record_stac_cannot_hold_is_left_out(tmp_path, caplog):
    records, out = tmp_path / "records", tmp_path / "out"
    write_record(records, "a")
    write_record(records, "b", spatial={})

    assert build(records, out, "https://x.org") == ["a"]
    assert "skipped b: no spatial.bbox" in caplog.text


def test_a_record_at_fault_stops_the_build(tmp_path):
    records, out = tmp_path / "records", tmp_path / "out"
    write_record(records, "a")
    build(records, out, "https://x.org")

    # `a` now points outside its own folder. Its collection stays published
    outside = GUIDE | {"locations": [{"url": "../b/guide.md"}]}
    write_record(records, "a", additional_assets=[outside])
    with pytest.raises(ValueError, match="is not a file beside the record"):
        build(records, out, "https://x.org")
    assert (out / "a" / "collection.json").exists()


def test_links_are_relative_by_default(tmp_path):
    out = tmp_path / "out"
    write_record(tmp_path / "records", "a")
    build(tmp_path / "records", out, "https://x.org")

    # Only the root says where the catalog lives
    assert links_of(out / "catalog.json")["self"] == "https://x.org/catalog.json"
    collection = links_of(out / "a" / "collection.json")
    assert "self" not in collection
    assert collection["root"] == "../catalog.json"
    assert collection["item"].startswith("./items/")
    # A link out of the catalog keeps its full address
    assert collection["cite-as"] == "https://doi.org/10.1234/demo"
    item = links_of(out / "a" / "items" / "a-maps.json")
    assert (item["collection"], item["root"]) == (
        "../collection.json",
        "../../catalog.json",
    )
    assert (
        read(out / "a" / "collection.json")["assets"]["guide"]["href"] == "./guide.md"
    )
    # A sidecar without the `describedby` role is an asset only
    assert "describedby" not in collection


def test_describedby_sidecars_are_linked(tmp_path):
    sidecar = GUIDE | {
        "roles": ["metadata", "describedby"],
        "media_type": "text/markdown",
    }
    write_record(tmp_path / "records", "a", additional_assets=[sidecar])
    expected = {"rel": "describedby", "type": "text/markdown", "title": "guide"}

    build(tmp_path / "records", tmp_path / "out", "https://x.org")
    links = read(tmp_path / "out" / "a" / "collection.json")["links"]
    assert expected | {"href": "./guide.md"} in links

    build(tmp_path / "records", tmp_path / "abs", "https://x.org", absolute=True)
    links = read(tmp_path / "abs" / "a" / "collection.json")["links"]
    assert expected | {"href": "https://x.org/a/guide.md"} in links


def test_without_a_base_url_nothing_states_an_address(tmp_path):
    out = tmp_path / "out"
    write_record(tmp_path / "records", "a")
    assert build(tmp_path / "records", out) == ["a"]

    root = links_of(out / "catalog.json")
    assert "self" not in root
    assert root["child"] == "./a/collection.json"
    assert links_of(out / "a" / "collection.json")["root"] == "../catalog.json"
    # The folder was only the base for working out links. It is written nowhere
    for path in out.rglob("*.json"):
        assert str(tmp_path) not in path.read_text()

    # An empty address, as an unset CI variable gives, is no address
    build(tmp_path / "records", out, "")
    assert "self" not in links_of(out / "catalog.json")

    with pytest.raises(ValueError, match="absolute links need a base URL"):
        build(tmp_path / "records", out, absolute=True)


def test_absolute_links_carry_the_base_url(tmp_path):
    out = tmp_path / "out"
    write_record(tmp_path / "records", "a")
    build(tmp_path / "records", out, "https://x.org", absolute=True)

    collection = links_of(out / "a" / "collection.json")
    assert collection["self"] == "https://x.org/a/collection.json"
    assert collection["root"] == "https://x.org/catalog.json"
    assert (
        links_of(out / "a" / "items" / "a-maps.json")["self"]
        == "https://x.org/a/items/a-maps.json"
    )
    guide = read(out / "a" / "collection.json")["assets"]["guide"]
    assert guide["href"] == "https://x.org/a/guide.md"
