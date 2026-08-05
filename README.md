# CDH Metadata Python Package

A toolkit to convert from the CDH Metadata Authoring format to common community
formats (i.e. STAC and OGC Records).

Inspired by the [pygeometa package](https://geopython.github.io/pygeometa/).

## How it works

```
authoring YAML  ──read_mcf──▶  dict  ──CDHRecord.from_mcf──▶  typed model
                                                                   │
                                          BaseOutputSchema.write() ▼
                                             STAC / OGC Records JSON
```

An authoring document (see `templates/full-standard.yaml` in
`cdh-metadata-standard`) is parsed into a lenient typed model, then handed to a
pluggable *output schema*. Each output schema implements the field mapping
defined in the standard's [`spec/crosswalk.md`](https://github.com/CGIAR-Climate-Data-Hub/cdh-metadata-standard/blob/main/spec/crosswalk.md).

## Usage

```sh
uv sync                                   # install
uv run metadata-tools schemas             # list output formats
uv run metadata-tools info      examples/example-dataset.yaml
uv run metadata-tools validate  examples/example-dataset.yaml
uv run metadata-tools generate  examples/example-dataset.yaml --schema stac
uv run metadata-tools generate  examples/example-dataset.yaml --schema ogc-records --output rec.json
```

As a library:

```python
from cdh_metadata_tools.io import read_mcf
from cdh_metadata_tools.model import CDHRecord
from cdh_metadata_tools.schemas import get_schema

record = CDHRecord.from_mcf(read_mcf("examples/example-dataset.yaml"))
print(get_schema("stac").write(record))
```

## Layout

```
src/cdh_metadata_tools/
  cli.py            # argparse CLI: schemas / info / validate / generate
  io.py             # read authoring YAML
  model.py          # CDHRecord pydantic model (internal representation)
  report.py         # sanity report powering `info`
  validation.py     # optional JSON Schema validation (jsonschema + referencing)
  schemas/
    base.py         # BaseOutputSchema ABC + geometry/themes/date helpers
    stac.py         # STAC Collection encoder (+ Item expansion)
    records.py      # OGC API - Records encoder
    __init__.py     # SCHEMAS registry
examples/           # sample record
tests/              # pytest (+ tests/data/mapspam2020.yaml real fixture)
```

See [`ROADMAP.md`](ROADMAP.md) for remaining work written up as suggested issues.

## Adding an output format

1. Subclass `BaseOutputSchema` (set `name`, `description`, implement `encode`).
2. Register it in `schemas/__init__.py`'s `SCHEMAS` dict.

DataPackage (Frictionless) is stubbed in the registry pending scope
confirmation; it will need the `frictionless` dependency (`uv add frictionless`)
and a mapping (the standard's crosswalk currently only covers STAC and OGC).

## Status

MVP. STAC output validates against the official STAC schemas
(`test_pystac_schema_validation` passes with network). Implemented so far:

- Core crosswalk (id, title, description, dates, license, keywords, access,
  contacts/providers, citation, top-level or citation-level DOI, version,
  links).
- **STAC output is a Collection** (per `spec/mapping-stac.md` §4.5): extent
  (spatial bbox + temporal interval), providers, `summaries`
  (`cgiar-cdh:scenarios`/`models`), collection-level `cgiar-cdh:*` and `themes`.
- Assets with alternate locations (extra `locations[]` -> Alternate Assets).
- Items generated from `data[]` entries with an `href_template` (one per token
  combination; the reserved `{variable}` token expands over variable names).
- Datacube (pinned to `datacube` v2.3.0, which validates Collections):
  `dimensions` -> `cube:dimensions` (discrete `values` + temporal `step`),
  `variables` -> `cube:variables` (each with a required `dimensions` list,
  defaulting to `[]` when unauthored).
- Classification: `classes[]` -> `classification:classes` on the relevant
  `cube:variables` entry; a `describedby` sidecar asset yields a
  `rel=describedby` link (also how OGC Records surfaces classes).
- Raster: variable `data_type` (numpy-style) and asset `nodata` -> Raster
  Extension `raster:bands` on raster assets (NOT inside `cube:variables`).
- File: human sizes like `"500 MB"` are converted to integer bytes (decimal);
  non-parseable sizes are omitted.
- Reduced-precision dates expand to full RFC 3339 (inclusive period end).
- Projection: `spatial.crs` -> `proj:code` on assets.
- Processing lineage (pinned to `processing` v1.2.0): `source` step ->
  collection-level `processing:lineage`/`:datetime`/`:software`; `code.url` ->
  `rel=processing-expression` links (with `cgiar-cdh:code_version`);
  `derived_from` -> `rel=derived_from`; subsequent steps -> asset-level
  `processing:*`.
- Climate: `climate.*` -> `cgiar-cdh:*` (collection-level) / `summaries`.
- OGC API - Records: core + contacts + themes + processing + `cgiar-cdh:*`.

Still `TODO(crosswalk)` in the encoders: Table extension for tabular data,
`spatial.resolution` -> cube grid `step`, `dct:spatial`, and `dcat:inSeries`.
