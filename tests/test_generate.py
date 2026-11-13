"""Smoke + mapping tests for the conversion pipeline, on real records."""

import json
from pathlib import Path
from typing import Any

import pystac
import pytest
import yaml

from cdh_metadata_tools.cli import run
from cdh_metadata_tools.io import load, read_record
from cdh_metadata_tools.report import build_report, format_report
from cdh_metadata_tools.targets import TARGETS, convert
from cdh_metadata_tools.targets.stac import to_collection
from cdh_metadata_tools.targets.stac.items import to_items
from cdh_metadata_tools.validation import FetchError, validate_record

DATA = Path(__file__).parent
EXAMPLE = DATA.parent / "examples" / "example-dataset.yaml"
MAPSPAM = DATA / "data" / "mapspam2020.yaml"

Record = dict[str, Any]


@pytest.fixture
def record() -> Record:
    return read_record(EXAMPLE)


@pytest.fixture
def mapspam() -> Record:
    return read_record(MAPSPAM)


def items_of(record: Record) -> list[dict[str, Any]]:
    return [item.to_dict() for item in to_items(record, DATA)]


@pytest.mark.parametrize("path", [EXAMPLE, MAPSPAM])
def test_fixtures_pass_the_schema(path: Path) -> None:
    """Needs network for the published schema; skipped when it is unreachable."""
    try:
        assert validate_record(read_record(path)) == []
    except FetchError:
        pytest.skip("CDH schema host unreachable (offline)")


@pytest.mark.parametrize("name", TARGETS)
def test_write_is_valid_json(record: Record, name: str) -> None:
    out = json.loads(json.dumps(convert(record, name)))
    assert out["id"] == "cdh-example-precip-anomaly"


# -- STAC: Collection structure -----------------------------------------
def test_stac_is_collection(record: Record) -> None:
    col = convert(record)
    assert col["type"] == "Collection"
    assert col["extent"]["spatial"]["bbox"] == [[21.8, -11.7, 51.4, 18.0]]
    # reduced-precision years expand to full RFC 3339 (inclusive end)
    assert col["extent"]["temporal"]["interval"] == [
        ["2021-01-01T00:00:00Z", "2040-12-31T23:59:59Z"]
    ]
    # providers are top-level on a Collection, not under properties
    assert "providers" in col
    assert "properties" not in col


def test_stac_datacube(record: Record) -> None:
    col = convert(record)
    assert any("datacube" in e for e in col["stac_extensions"])
    # a templated entry is described once, as the asset its Items share
    shared = col["item_assets"]["precip-anomaly-cog"]
    dims = shared["cube:dimensions"]
    assert dims["x"]["step"] == 0.25
    assert dims["scenario"]["values"] == ["ssp245", "ssp585"]
    var = shared["cube:variables"]["precip_anomaly"]
    assert var["type"] == "data"
    assert var["unit"] == "mm"


def test_stac_climate(record: Record) -> None:
    assert convert(record)["cgiar-cdh:mip_era"] == "CMIP6"


# -- STAC: real MapSPAM record -------------------------------------------
def test_mapspam_collection(mapspam: Record) -> None:
    col = convert(mapspam)
    assert col["id"] == "spam2020"
    assert col["extent"]["spatial"]["bbox"] == [[-180, -90, 180, 90]]
    # top-level doi (not nested under citation) is picked up
    assert col["sci:doi"] == "10.7910/DVN/SWPENT"
    # the non-templated Zarr entry is a Collection asset
    assert "zarr" in col["assets"]
    # the templated COG entry is NOT a Collection asset
    assert "cogs" not in col["assets"]
    # the xy grid becomes x and y; crop + technology dimensions present
    dims = col["assets"]["zarr"]["cube:dimensions"]
    assert set(dims) == {"x", "y", "crop", "technology"}


def test_mapspam_item_expansion(mapspam: Record) -> None:
    items = items_of(mapspam)
    # href_template "spam2020-{variable}-{technology}.tif" has no time axis,
    # so its 4 variables x 3 technologies = 12 files share one Item
    assert len(items) == 1
    assets = items[0]["assets"]
    assert len(assets) == 12
    hrefs = {asset["href"] for asset in assets.values()}
    assert any(h.endswith("spam2020-yield-irrigated.tif") for h in hrefs)
    # each asset states its position on the axes the files are split on
    assert assets["yield-irrigated"]["cgiar-cdh:partition"] == {
        "variable": "yield",
        "technology": "irrigated",
    }


def test_report(mapspam: Record) -> None:
    rep = build_report(mapspam, DATA)
    assert rep["identity"]["id"] == "spam2020"
    assert rep["content"]["structures"] == ["zarr", "cogs"]
    assert rep["outputs"]["stac"]["items"] == 1
    assert "datacube" in rep["outputs"]["stac"]["exts"]
    text = format_report(rep)
    assert "stac items    1" in text
    assert "version       v2r2" in text
    assert "data entries  2" in text


def test_report_says_when_a_target_cannot_publish(mapspam: Record) -> None:
    """A record with no bbox is valid. It is described, and STAC says why it is left out."""
    rep = build_report(mapspam | {"spatial": {"geography": ["world"]}}, DATA)
    assert rep["identity"]["id"] == "spam2020"
    assert rep["outputs"]["stac"].startswith("not published: spam2020: no spatial.bbox")
    assert "stac          not published" in format_report(rep)


def test_datetimes_are_rfc3339(mapspam: Record) -> None:
    """Every emitted datetime must parse as RFC 3339."""
    from datetime import datetime

    def parse(v: str) -> None:
        datetime.fromisoformat(v)

    col = convert(mapspam)
    for v in col["extent"]["temporal"]["interval"][0]:
        if v is not None:
            parse(v)
    for it in items_of(mapspam):
        for key in ("datetime", "start_datetime", "end_datetime"):
            if it["properties"].get(key) is not None:
                parse(it["properties"][key])


def test_pystac_structural(record: Record, mapspam: Record) -> None:
    """Offline structural validation via the pystac object model."""
    for rec in (record, mapspam):
        pystac.Collection.from_dict(convert(rec))
        for item in items_of(rec):
            pystac.Item.from_dict(item)


def test_pystac_schema_validation(mapspam: Record) -> None:
    """Full JSON-Schema validation (core + extensions).

    Requires network access to the STAC schema hosts; skipped automatically
    when they are unreachable (e.g. an offline sandbox). Runs for real in CI.
    """
    try:
        to_collection(mapspam).validate()
        to_items(mapspam, DATA, validate=True)
    except pystac.validation.GetSchemaError:
        pytest.skip("STAC schema hosts unreachable (offline)")


# -- reading and the CLI ---------------------------------------------------
def test_invalid_record_is_reported_in_one_line(tmp_path, monkeypatch) -> None:
    schema = {
        "type": "object",
        "properties": {"id": {"type": "string", "pattern": "^[a-z-]+$"}},
    }
    monkeypatch.setattr(
        "cdh_metadata_tools.validation.load_schema", lambda version, path=None: schema
    )
    path = tmp_path / "bad.yaml"
    path.write_text("cdh_schema_version: v0.5.0\nid: Bad_Id\n")
    with pytest.raises(ValueError) as error:
        load(path)
    assert str(error.value) == f"{path}: $.id: 'Bad_Id' does not match '^[a-z-]+$'"
    # the CLI turns that into one line and a failing exit code
    assert run(["generate", str(path)]) == 2

    path.write_text("just: text\n")
    with pytest.raises(ValueError, match="not a CDH record"):
        load(path)


def test_cli_generate_and_info(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(
        "cdh_metadata_tools.validation.load_schema", lambda version, path=None: {}
    )
    out = tmp_path / "collection.json"
    assert run(["generate", str(EXAMPLE), "--output", str(out)]) == 0
    assert json.loads(out.read_text())["type"] == "Collection"
    assert run(["info", str(MAPSPAM)]) == 0
    assert "spam2020" in capsys.readouterr().out
    # A record STAC cannot hold is still a valid record
    plain = tmp_path / "plain.yaml"
    plain.write_text(yaml.safe_dump(read_record(MAPSPAM) | {"spatial": {}}))
    assert run(["info", str(plain)]) == 0
    assert "not published" in capsys.readouterr().out


def test_every_command_works_offline_with_a_schema_file(
    tmp_path, monkeypatch, capsys
) -> None:
    def offline(url, timeout):
        raise OSError("network is down")

    monkeypatch.setattr("cdh_metadata_tools.validation.urlopen", offline)
    schema = tmp_path / "schema.json"
    schema.write_text("{}")
    local = ["--schema-file", str(schema)]
    for command in ("validate", "info", "generate"):
        assert run([command, str(EXAMPLE), *local]) == 0
    records = tmp_path / "records" / "example"
    records.mkdir(parents=True)
    (records / "example.yaml").write_text(EXAMPLE.read_text())
    # The STAC schemas are downloaded too, so an offline build skips that check
    out = str(tmp_path / "out")
    assert run(["build", str(records.parent), out, *local, "--no-validate"]) == 0
    assert "built 1, not validated: cdh-example" in capsys.readouterr().out


def test_a_failed_schema_download_names_the_file(tmp_path, monkeypatch, capsys) -> None:
    def offline(url, timeout):
        raise OSError("not found")

    monkeypatch.setattr("cdh_metadata_tools.validation.urlopen", offline)
    path = tmp_path / "future.yaml"
    path.write_text("cdh_schema_version: v9.9.9\nid: x\n")
    for command in ("validate", "info", "generate"):
        assert run([command, str(path)]) == 2
        assert (
            f"error: {path}: cannot fetch the schema for v9.9.9"
            in capsys.readouterr().err
        )
