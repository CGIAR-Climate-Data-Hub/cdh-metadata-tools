# Roadmap / suggested issues

The STAC format covers the core crosswalk plus the Datacube, Table, Scientific,
Version, Projection, File, Classification, Alternate Assets, Contacts,
Processing and Themes extensions, for v0.5.0 of the standard. STAC output validates against the
official schemas (`test_pystac_schema_validation` passes with network). The
items below are the remaining work plus decisions the team should confirm.

## 1. Mappings the first encoder had that are not ported yet

The first STAC encoder (`schemas/stac.py` in the git history) mapped these.
The schema-driven format in `formats/stac/` does not yet. Port each one as a
record needs it:

- `processing[].derived_from[]` entries that name another record by `id`.
  Entries with a `url` are mapped.
- `additional_links[]` entries that name another record by `id`. Entries with a
  `url` are mapped.
- `climate.scenarios`/`models` -> `summaries`.

## 2. A record with no bbox

`to_collection` refuses a record with no `spatial.bbox`, and `build` skips it
with a warning. Decide whether such a record should become an unlocated Item
or stay out of the STAC catalog.

## 3. OGC API - Records output (dropped for now)

The encoder was removed because nothing consumes it yet. It is in the git
history (`schemas/records.py`) if a consumer turns up. It would come back as
`formats/ogc_records.py`.

## 4. DataPackage output format (deferred, scope-dependent)

Tabular uploads to the hub should also emit a Frictionless Data Package. This
needs the `frictionless` dependency and a mapping (the standard's crosswalk
does not cover it yet). Blocked on a scope decision with the team. It would be
`formats/datapackage.py`.

## 5. Full schema validation in CI

`tests/test_generate.py::test_pystac_schema_validation` and
`test_fixtures_pass_the_schema` pass when the schema hosts are reachable; they
self-skip offline. Ensure CI has network so they run for real, and consider
vendoring the schemas for offline validation.

## 6. Extension versions must support Collections (for Brayden)

`mapping-stac.md` places several extension fields at the **Collection** level,
but not every extension version validates Collections. **datacube** has to be
declared as `v2.3.0`: pystac 1.16 still pins v2.2.0, so `structures.py`
overrides it until pystac catches up.

The standard should fix the extension versions it targets so authors and tools
stay aligned.

## 7. Marked simplifications

Each is a `NOTE:` comment in the code, with the condition for lifting it:

- Only the JSON Schema is checked. The standard's cross-field checks run in
  its own CI.
- Several bboxes: 2D only, and a box crossing the antimeridian is not handled.
- Sub-daily time axes are not enumerated from `extent` + `step`.
- A templated `file_index` slice carries no datacube or table description.
- A templated `file_index` slice, and a file that nothing dates, carry no
  `cgiar-cdh:partition`. `mapping-stac.md` 5.4 asks for it, but the v0.5.0
  encoding schema forbids the field on any Collection asset. The standard has
  to settle which is right.
- `file:checksum` from an inventory is not emitted.
- An Item written to STAC GeoParquet loses a NaN or infinite fill value: the
  writer stores `nodata` as a number only. The Collection still states it.
- Every collection hangs off the root. `parent` and version links come later.
- `previous_version` is not linked. Superseded releases have to be published
  first, as `<id>_<version>` (mapping-stac.md 7).
- A `spatial.crs` that is an OGC CRS URI, PROJ or WKT string gets no
  `proj:code`.
- Classes inside a `bands` list are not schema-checked: the Classification
  extension only knows `raster:bands` and the asset.
