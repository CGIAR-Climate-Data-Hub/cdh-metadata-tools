# CDH Metadata Python Package

A toolkit to convert from the CDH Metadata Authoring format to common community
formats (STAC for now).

Inspired by the [pygeometa package](https://geopython.github.io/pygeometa/).

## How it works

```
authoring YAML  ──read_record──▶  dict  ──validate_record──▶  checked dict
                                                                  │
                                              targets.convert()   ▼
                                                              STAC JSON
```

An authoring document (see `templates/full-standard.yaml` in
`cdh-metadata-standard`) is read into a plain dict and checked against the CDH
JSON Schema release it names in `cdh_schema_version`. The schema is the only
record model. The checked dict is then handed to a pluggable *target*.
Each target implements the field mapping defined in the standard's
[`spec/crosswalk.md`](https://github.com/CGIAR-Climate-Data-Hub/cdh-metadata-standard/blob/main/spec/crosswalk.md).

## Usage

```sh
uv sync                                   # install
uv run metadata-tools info      examples/example-dataset.yaml
uv run metadata-tools validate  examples/example-dataset.yaml
uv run metadata-tools generate  examples/example-dataset.yaml --target stac
uv run metadata-tools generate  examples/example-dataset.yaml --output collection.json

# Build a static STAC catalog. Every collection is rebuilt on each run.
uv run metadata-tools build ../catalog/records out
uv run metadata-tools build ../catalog/records out --base-url https://example.org/stac
```

`generate` prints one record as a STAC Collection. `build` writes the whole
catalog: the root, every Collection, and their Items.

Every command checks its records, and downloads the schema for each record's
version to do so. Pass `--schema-file` to any command to check against a local
copy instead. A fully offline `build` also needs `--no-validate`.

As a library:

```python
from cdh_metadata_tools.targets import convert
from cdh_metadata_tools.io import load

record = load("examples/example-dataset.yaml")  # read and check
convert(record, "stac")  # the Collection as a dict
```

For anything beyond serializing, work with the pystac objects directly:

```python
from pathlib import Path

from cdh_metadata_tools.targets.stac import to_collection
from cdh_metadata_tools.targets.stac.items import to_items

collection = to_collection(record)  # a live pystac.Collection
items = to_items(record, Path("examples"))  # the folder the record lives in
```

## Layout

```
src/cdh_metadata_tools/
  cli.py            # argparse CLI: info / validate / generate / build
  io.py             # read authoring YAML; load() also checks it; get() reads a field
  validation.py     # JSON Schema validation against the record's release
  report.py         # sanity report powering `info`
  targets/
    __init__.py     # convert(), summary() and the TARGETS list
    stac/
      __init__.py   # exports convert(), summary() and to_collection()
      collection.py # the record-to-Collection mapping
      template.py   # expands an href_template into its files
      items.py      # templated, inventoried and per-area entries as Items
      assets.py     # what goes on one asset: size, mirrors, projection, bands
      structures.py # dimensions and variables as datacube or table fields
      processing.py # processing steps as fields and provenance links
      extensions.py # the extensions pystac lacks, and the version of each
      common.py     # date, bbox and other helpers that read a record
      catalog.py    # build(), the static catalog builder
examples/           # sample record
tests/              # pytest (+ tests/data/mapspam2020.yaml real fixture)
```

See [`ROADMAP.md`](ROADMAP.md) for remaining work written up as suggested issues.

## Adding a target

Add `targets/<name>.py` (or a package) with two functions:

- `convert(record: dict) -> dict`: the record in that form.
- `summary(record: dict, folder: Path) -> dict`: a few counts of what it would
  publish, shown by `info`.

Both raise `ValueError` when the target cannot hold the record. Nothing else
needs to change: `generate` and `info` pick up whatever is in `targets/`.

## How data entries become Items

- A plain entry stays a Collection asset.
- Files split on a time axis give one Item per file.
- Files split on any other axis (crop, scenario, variable) share one Item, one
  asset per file.
- An entry with its own `spatial` and a single file gives one Item.
- Each `file_index` is a Collection asset. Only a `cdh-inventory` is read to
  make Items. A `stac-geoparquet` index is also linked with `rel=items`.
- An Item must have a time. Files that nothing dates, in a record with no
  closed `temporal` and not split on a time axis, are Collection assets, one
  per file.

An entry whose Items cannot be worked out is skipped with a warning. The rest
of the record is still published.

## The root catalog

Nothing about a particular deployment is in the code. To set the root
catalog's id, title, description, or extra links, write a normal STAC Catalog
file and pass it with `--catalog`:

```json
{
  "type": "Catalog",
  "stac_version": "1.1.0",
  "id": "my-hub",
  "title": "My Data Hub",
  "description": "Spatial datasets in My Data Hub",
  "links": [{ "rel": "related", "href": "https://example.org/datasets", "title": "All datasets" }]
}
```

`build` keeps everything in that file and rebuilds only the navigation links
(`self`, `root`, `child`). Use absolute URLs in your own links. Without
`--catalog`, a plain default root is written.

## Links and hosting

Links inside the catalog are relative, so `out` can be served from any host,
or opened from disk, without rebuilding. `--base-url` decides whether the
catalog also says where it lives:

| Command | Links | Stated address |
| --- | --- | --- |
| `build records out` | relative | none |
| `build records out --base-url URL` | relative | on the root catalog only |
| `build records out --base-url URL --absolute` | full URLs | on every object |

Leave `--base-url` out for a catalog you open from disk or hand over as a
folder. Give it for one you publish: build locally, then upload the folder
with a tool such as `rclone`. `--absolute` needs `--base-url`.

In STAC's terms these are a self-contained, a relative published and an
absolute published catalog.

## What build does on each run

`build` rebuilds every collection on every run, so the output always matches
the records. It keeps no state between runs. A collection whose record was
deleted is removed.

To upload only what changed, use a tool that compares file contents, such as
`rclone sync --checksum`. A tool that compares timestamps would upload every
file each time.

Output layout: `<out>/<id>/collection.json` and
`<out>/<id>/items/<item_id>.json`. A collection with more than 1,000 Items
gets one `<out>/<id>/items.parquet` instead: a STAC GeoParquet file holding
every Item. The Collection points at it twice: a `rel=items` link for STAC
clients, and a `stac-geoparquet` asset, which STAC Browser shows. A daily series as
JSON is megabytes of links and tens of thousands of files. Read the file with
DuckDB, `rustac` or `stac-geoparquet`. A file beside a record is copied beside its
collection only when the record points at it with a relative location, such as
an inventory CSV.

`build` checks its output against the STAC schemas: the root catalog, every
Collection and the first Item of each data entry. The schemas are downloaded.
`--no-validate` skips the check, for a quick run or one with no network.

## Status

MVP, targeting v0.5.0 of the standard. A record that names another minor or
major release is still converted, with a warning that some fields may not be
carried. Bump `MAPPED_VERSION` in `targets/stac/collection.py` with the
mappings. STAC output validates against the
official STAC schemas (`test_pystac_schema_validation` passes with network).
Implemented so far:

- Core crosswalk: id, title, description, license, keywords, created and
  updated dates, and providers (contacts of one organization merged).
- Contacts: every `contact[]` entry in full -> `contacts[]`, with email,
  roles, and `orcid` or `ror` as `identifier`.
- Themes: `cdh.domain`, `commodities` and keywords that name a `scheme` ->
  `themes[]`, grouped by vocabulary.
- Scientific: `doi`, `citation` and `related_publications` -> `sci:doi`,
  `sci:citation` and `sci:publications`.
- Version: `version` and `deprecated`.
- Links: `additional_links[]` entries with a `url`, carrying `rel`, `title`
  and `description`.
  An additional asset with the `describedby` role is also a `describedby`
  link.
- **STAC output is a Collection** (per `spec/mapping-stac.md` §4.5): extent
  (spatial bbox + temporal interval) and collection-level `cgiar-cdh:*`
  fields, including `series`, `funding`, `spatial.geography` and the scalar
  `climate.*` fields.
- Items generated from `data[]` entries with an `href_template`, a
  `cdh-inventory`, or their own `spatial` (the reserved `{variable}` token
  expands over variable names).
- Datacube (declared as `datacube` v2.3.0): gridded structures ->
  `cube:dimensions` and `cube:variables`, with `x`/`y` taken from an `xy`
  dimension's `step`.
- Table: structures with no grid -> `table:columns` and
  `table:primary_geometry`.
- Projection: `spatial.crs` -> `proj:code` on data assets and Items, when it
  is an authority code such as `EPSG:4326`.
- File: `file_size` -> `file:size` in whole bytes (units are powers of 1000).
- Alternate Assets: every location after the first -> an `alternate` href,
  keyed by its title. Each file of a templated entry gets one per location.
- Bands: on raster files, variable `data_type`, `nodata` and `unit` -> the
  STAC 1.1 band fields. A file of one variable states them on the asset; a
  file of several gets a `bands` list.
- Classification: integer `variables[].categories` ->
  `classification:classes`, beside the band fields.
- Processing: the `source` step -> `processing:lineage`, `:datetime` and
  `:software` on every producer in `providers`. Later steps go on each
  asset that names them in `processing_steps`. Every `code.url` is a
  `processing-expression` link and every `derived_from` url a `derived_from`
  link, carrying their versions.
- Reduced-precision dates expand to full RFC 3339 (inclusive period end).

Not mapped yet: see [`ROADMAP.md`](ROADMAP.md) §1.
