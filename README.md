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
uv run metadata-tools generate  tests/data/glw4-2020.yaml --schema stac --output catalog/
```

`--output` takes a `.json` file or a directory. A STAC record whose `data[]`
carries raster data becomes a Collection *and* Item files, so it needs a
directory - asking for a single file is refused rather than silently dropping
the Items. Records that produce one document (no raster data, or no spatial
extent at all) write to either. `--no-validate` skips STAC schema validation, which needs network to
fetch the extension schemas.

As a library:

```python
from pathlib import Path

from cdh_metadata_tools.io import read_mcf
from cdh_metadata_tools.model import CDHRecord
from cdh_metadata_tools.schemas import get_schema

record = CDHRecord.from_mcf(read_mcf("examples/example-dataset.yaml"))
get_schema("stac").save(record, Path("catalog"))  # the whole graph
get_schema("stac").encode(record)  # the Collection as a dict
```

For anything beyond serializing, work with the pystac object directly:

```python
from cdh_metadata_tools.schemas.stac import build_collection

collection = build_collection(record)  # a live pystac.Collection
collection.validate_all()
collection.normalize_and_save("catalog")
```

## Layout

```
src/cdh_metadata_tools/
  cli.py            # argparse CLI: schemas / info / validate / generate
  io.py             # read authoring YAML
  model.py          # CDHRecord pydantic model (internal representation)
  report.py         # sanity report powering `info`
  validation.py     # optional JSON Schema validation (jsonschema + referencing)
  extensions.py     # STAC extensions pystac does not ship, in pystac's shape
  schemas/
    base.py         # BaseOutputSchema ABC (encode / write / save)
    common.py       # mappings both formats share (contacts, themes, citation)
    spatial.py      # bbox helpers
    temporal.py     # date expansion + coverage
    stac.py         # STAC Collection encoder (+ Item expansion)
    records.py      # OGC API - Records encoder
    __init__.py     # SCHEMAS registry
examples/           # sample record
tests/              # pytest (+ real fixtures in tests/data/)
```

See [`ROADMAP.md`](ROADMAP.md) for remaining work written up as suggested issues.

## Adding an output format

1. Subclass `BaseOutputSchema` (set `name`, `description`, implement `encode`).
2. Register it in `schemas/__init__.py`'s `SCHEMAS` dict.

DataPackage (Frictionless) is stubbed in the registry pending scope
confirmation; it will need the `frictionless` dependency (`uv add frictionless`)
and a mapping (the standard's crosswalk currently only covers STAC and OGC).

## Where a record's parts land

```
CDH record
├─ no spatial.bbox   →  one unlocated Item, no Collection; every entry an asset
└─ spatial.bbox      →  a Collection, with data[] routed on media type:
   │
   ├─ media_type image/*            RASTER - a scene you find by space and time
   │  ├─ no href_template           →  one asset on the {id}-data Item
   │  └─ href_template
   │     ├─ token names a temporal dimension  →  one Item per value, {id}-{value}
   │     └─ every other token                 →  asset key inside that Item
   │
   └─ anything else                 STORE / TABLE - opened whole, nothing to search
      ├─ no href_template           →  one Collection asset
      └─ href_template              →  glob asset {name}, then {name}_{values}

additional_assets[]                 →  always a Collection asset, whatever its media type
```

Refused, each naming its remedy: raster data with no temporal date or interval;
a template naming two temporal dimensions; a duplicate asset key or name; and a
single-file `--output` for a record that generates Items.

## Status

MVP. STAC output validates against the official STAC schemas
(`test_pystac_schema_validation` passes with network). Implemented so far:

- Core crosswalk (id, title, description, dates, license, keywords, access,
  contacts/providers, citation, top-level or citation-level DOI, version,
  links).
- **A record with a spatial extent is a Collection**: extent (spatial bbox +
  temporal interval), providers, `summaries` (`cgiar-cdh:scenarios`/`models`),
  collection-level `cgiar-cdh:*` and `themes`. **A record without one is a
  single unlocated Item** (`geometry: null`, no `bbox`) and no Collection: a
  Collection extent must be real numbers, so the alternative would be a
  fabricated global bbox matching every spatial search. That Item comes out
  unparented, for a wider catalogue to adopt.
- Assets with alternate locations (extra `locations[]` -> Alternate Assets).
- **Rasters become Items, stores and tables stay Collection assets.** Routed on
  media type: `image/*` is a scene you find by space and time, and only Items
  are searchable - STACIT, odc-stac, stackstac and a stac-geoparquet mirror all
  read Items, never Collection assets. A Zarr store or a Parquet table is opened
  whole, so it has nothing to search for and stays on the Collection.
- One Item per temporal position, carrying that position's `href_template`
  files as assets keyed by the remaining token combination (the reserved
  `{variable}` token expands over variable names). Cube axes are asset keys,
  not Items, because the raster loaders select variables by asset key and
  silently fuse Items that share a footprint and timestamp; time is the
  exception, being the axis STAC search is built on - see ROADMAP 9.
- A templated store or table is Hive-style partitioning, so it collapses to one
  glob asset (`crop=*/part.parquet`) the reader prunes for itself, with the
  individual files listed after it.
- `cgiar-cdh:partition` on every templated asset (its position on the cube axes)
  and on Item `properties` (the axes that Item spans), alongside
  `cgiar-cdh:domain`, `cgiar-cdh:resource_type` and `sci:doi`. Item properties
  are what a stac-geoparquet mirror turns into top-level columns, so a facet
  left only on the Collection cannot be filtered on - see ROADMAP 13.
- Datacube (using the version provided by PySTAC, currently v2.2.0):
  `dimensions` -> `cube:dimensions` (discrete `values` + temporal `step`),
  `variables` -> `cube:variables` (each with a required `dimensions` list,
  defaulting to `[]` when unauthored).
- Classification: `classes[]` -> `classification:classes` on the relevant
  `raster:bands` entry, the only placement the extension validates (ROADMAP
  6b); a `describedby` sidecar asset yields a `rel=describedby` link (also how
  OGC Records surfaces classes).
- Bands: variable `data_type`/`unit`, asset `nodata`, and classifications ->
  `raster:bands` on array assets of any format, Zarr included (not inside
  `cube:variables`). Omitted when a band would carry only `name`/`unit`, since
  `cube:variables` already states those. `data_type` maps onto the Raster enum,
  degrading to `other` with a warning when a numpy dtype has no equivalent.
- File: human sizes like `"500 MB"` are converted to integer bytes (decimal);
  non-parseable sizes fail Pydantic validation.
- Reduced-precision dates expand to full RFC 3339 (inclusive period end).
- Projection: `spatial.crs` -> `proj:code` on assets.
- Processing lineage: processing chains live on Collection assets or Item
  properties, as required by the extension; `code.url` ->
  `rel=processing-expression` links (with `cgiar-cdh:code_version`);
  `derived_from` -> `rel=derived_from`; subsequent steps -> asset-level
  `processing:*`.
- Climate: `climate.*` -> `cgiar-cdh:*` (collection-level) / `summaries`.
- Grid spacing: `spatial.resolution` derives `x`/`y` spatial `cube:dimensions`
  with a `step` for a degree grid, or `raster:bands[].spatial_resolution` for a
  metre one. `cgiar-cdh:spatial_resolution` keeps only point and polygon
  reporting units, and a `z` dimension serializes as datacube's spatial/z axis.
- Scientific: `doi`, `citation` and `related_publications` -> `sci:doi`,
  `sci:citation` and `sci:publications`.
- Version: `version` and `deprecated` ride the Version extension; a
  `previous_version` URL becomes its `predecessor-version` link, and a bare id
  warns rather than becoming a link to nowhere.
- Discovery facets: `spatial.geography`, `series` and `funding` ->
  `cgiar-cdh:*`; `joins[]` -> `rel=related` links carrying
  `cgiar-cdh:left_fields`/`right_fields`.
- Table: `dimensions[]` + `variables[]` -> `table:columns` and
  `spatial.geometry_column` -> `table:primary_geometry`, on the Collection when
  every asset is a table and on the asset when the record mixes formats. The
  same authored fields are cube axes for a gridded asset and columns for a
  tabular one - what differs is the asset, not the record.
- Footprints: `spatial.bbox` may list disjoint boxes; the geometry draws each
  one rather than their union, so it never claims the gaps between them.
- OGC API - Records: core + contacts + themes + processing + `cgiar-cdh:*`.

Every `cgiar-cdh:` field goes through `CDHExtension`, so the encoding schema
URI is declared with the fields rather than beside them - and the schema is
strict, rejecting any it does not define.

The one remaining `TODO(crosswalk)` is `dct:spatial` / `dcat:inSeries` on the
OGC Records side; STAC already carries both as `cgiar-cdh:geography` and
`cgiar-cdh:series`.
