# Roadmap / suggested issues

The STAC and OGC API - Records encoders cover the core crosswalk plus the
Datacube, Classification, Raster, Projection, Processing, Themes, Climate,
Scientific, Version, Table and CDH extensions. STAC output validates against the official schemas
(`test_pystac_schema_validation` passes with network). The items below are the
remaining `TODO(crosswalk)` markers plus decisions the team should confirm.

## 1. Table extension for tabular data (resolved)

`spec/mapping-stac.md` §4.4: tabular data should use the Table Extension
(`table:columns`), and `spatial.geometry_column` maps to
`table:primary_geometry`. `joins[]` entries should emit a link to each `target`
with the `left_fields`/`right_fields` pairing carried as `cgiar-cdh:` link
fields. This is also the branch that connects to the deferred **DataPackage**
output, since both describe columnar data.

- Add `variables`-as-columns encoding when `resource_type`/media type is tabular.
- Detect tabular vs array data to choose Table vs Datacube.
- Make the non-integer class warning conditional on the variable being
  raster-backed. It is unconditional today, which is correct while only
  `raster:bands` is emitted, but string classes are legitimate for a tabular
  categorical column — warning on every such record trains people to ignore
  warnings.

## 2. `spatial.resolution` -> cube grid `step` (resolved)

`spatial.resolution[]` grid entries derive `x`/`y` spatial `cube:dimensions`
with a `step` and a `reference_system`, synthesized from `spatial.bbox` and
`spatial.crs` - the record already carries everything needed, so nothing new is
authored. `xy` is shorthand for the same spacing on both axes; `x` and `y` state
them separately when they differ. An axis the record authors itself wins.

`step` is **positive** on both axes: `extent` is `[min, max]`, so it is the
space between successive values, not a north-up geotransform's signed pixel
size. That also sidesteps 18 - a step asserts spacing, not a pixel count, so
nothing depends on whether the bbox bounds pixel edges or centres.

Units decide the destination, because a cube extent is the record's WGS84 bbox:

| authored `unit` | goes to |
|---|---|
| degree | `cube:dimensions[].step` |
| metre | `raster:bands[].spatial_resolution`, which is *defined* in metres |

A degree value in the raster field would read as centimetres, and a metre step
against a degree extent describes nothing, so neither is emitted for the wrong
unit. `cgiar-cdh:spatial_resolution` keeps only point and polygon reporting
units, matching its `["point", "polygon"]` enum in the encoding schema.

## 3. OGC Records: `dct:spatial` and `dcat:inSeries`

Per the crosswalk, `spatial.geography[]` -> `properties["dct:spatial"]` (place
IRIs, GeoDCAT) and `series` -> `properties["dcat:inSeries"]` (DCAT 3 dataset
series). Neither is emitted yet **by the OGC Records encoder**; STAC carries
both as `cgiar-cdh:geography` and `cgiar-cdh:series`, so this is the remaining
half.

## 4. DataPackage output schema (deferred, scope-dependent)

Tabular uploads to the hub should also emit a Frictionless Data Package. This
needs the `frictionless` dependency and a mapping (the standard's crosswalk
currently only covers STAC and OGC). Blocked on a scope decision with the team.
Scaffolding: a `DataPackageOutputSchema` in `schemas/datapackage.py` registered
in `schemas/__init__.py`.

## 5. Full schema validation in CI

`tests/test_generate.py::test_pystac_schema_validation` runs `validate_dict`
(core + extensions) and passes when the STAC schema hosts are reachable; it
self-skips offline. Ensure CI has network so it runs for real, and consider
vendoring the schemas for offline validation.

The 1.14.3 `oneOf` caveat no longer applies: on pystac 1.15.2 `validate_dict`
evaluates the Collection branch correctly, and the test now covers every fixture
and every generated Item, not just one Collection.

## 6. Extension versions (resolved)

Neither extension was "Items-only" — that claim was wrong:

- **datacube** `v2.2.0` validates Collections; the `v2.3.0` pin is gone. The real
  failure was a missing `cube:variables[].dimensions` (§7).
- **processing**: no version defines Collection *root* fields. Placement was the
  bug, not the version — Collections take them on assets, Items on `properties`.

Modeled extension versions come from PySTAC's modular extension packages and
are locked by `uv`. The four PySTAC does not ship - `processing`, `themes`,
`alternate-assets`, `contacts` - are implemented in `extensions.py` following
PySTAC's own extension shape, so their URIs are declared as a side effect of
setting their fields rather than by hand.

## 6b. `raster:bands`, not core `bands` (resolved)

Output uses `raster:bands` on every array asset — Zarr as well as GeoTIFF — even
though STAC 1.1 core `bands` is the successor. Reason: the Classification
extension validates `classification:classes` **only** inside `raster:bands`,
`assets.*`, `item_assets.*` and `summaries`. In core `bands` (or in
`cube:variables`) the classes pass validation but are never inspected — a
deliberately malformed class object slips through.

`raster:bands` is the one placement that is both validated and per-variable, and
it is the only one pystac's `ClassificationExtension.ext()` binds to. Variables
therefore appear twice: `cube:variables` for cube semantics, `raster:bands` for
physical and classification metadata. The duplication is accepted.

Revisit when the Classification extension adds core `bands` (it already reaches
into `raster:bands` and `mlm:output`, so extension-owned objects are an
established pattern there — worth an upstream PR for `cube:variables` too).

## 6c. Table vs Datacube

Deferred: every record is gridded, so there is nothing to design against. Note
Zarr and COGs are the same data in two encodings, so sub-collections would
wrongly split them. Decide when a tabular distribution appears, keyed on media
type.

## 7. Assumptions to confirm with the team

Two encoder decisions were made pragmatically and should be validated against
the standard's intent:

- **`file:size` units.** Human strings like `"500 MB"` are parsed as *decimal*
  bytes (500 x 1,000,000), not binary (1,024^2), and non-parseable values are
  omitted rather than guessed. Consider requiring integer bytes in the authoring
  YAML to remove the ambiguity. Note this also changes OGC Records link
  `length`, which is now an integer byte count rather than the authored string.
- **Contact roles.** `licensor`/`producer`/`processor` become STAC providers;
  `point-of-contact`/`custodian` have no provider equivalent and go to the
  Contacts extension. A contact with an email appears in both.
- **Classification values.** Must be integers (the extension requires it);
  non-integer classes are dropped with a warning.
- ~~**Variable `dimensions` default.**~~ Answered by v0.3.0: *"omit when it
  spans all declared dimensions"*. The encoder now fills an omitted
  `dimensions` with every cube axis, including the `x`/`y` derived from the
  grid - a gridded variable does span them.

## 8. Fill citation metadata from a DOI

Worth doing — verified against real CDH DOIs. `https://doi.org/<doi>` with
`Accept: application/vnd.citationstyles.csl+json` returns CSL-JSON, and the same
endpoint covers DataCite and Crossref:

| CSL-JSON | CDH `citation` |
|---|---|
| `title` | `title` |
| `author[].family`/`given`, or `literal` for organisations | `authors[]` |
| `issued.date-parts[0][0]` | `date` |
| `publisher` | `publisher` |
| `URL` | `url` |

Design notes:

- Fill only missing fields; never overwrite an authored value. DOI metadata can
  disagree with the record (concept vs version DOIs, updated landing pages).
- Make it an explicit command (`metadata-tools enrich RECORD.yaml`), not part of
  `generate`. The encoders must stay offline and deterministic.
- Also applies to `related_publications[].doi`.
- No new dependency: stdlib `urllib` is enough for a single request.

## 9. Temporal axis -> Items (resolved)

Items are keyed on spatiotemporal position, not on cube axes: every other axis
becomes an asset key. This is forced by the raster loaders, which select
variables by asset key and silently fuse Items sharing a footprint and
timestamp — which every slice of a CDH cube does:

| Tool | Selection | Failure with Item-per-slice |
|---|---|---|
| odc-stac | `bands=` (asset keys) | `groupby="time"` fuses same-timestamp Items, first valid pixel wins |
| stackstac | `assets=` (asset keys) | duplicate time coords, band dim of 1 |
| GDAL STACIT | `asset=` | virtual mosaic; `OVERLAP_STRATEGY` collapses identical footprints |

No error in any of them — you get a plausible array with variables silently
overwriting each other.

A **temporal** token is the one safe exception, since all three stack on time
correctly — and it is the axis STAC search is built on, so folding it into asset
keys loses the only thing a catalogue can filter. Implemented: tokens naming a
`dimensions[]` entry with `type: temporal` split into one Item each, taking that
value as the Item's datetime; every other token stays an asset key within. A
template naming no temporal dimension is unchanged, one Item as before.

More than one temporal token is refused rather than guessed: an Item takes a
single position in time, and combining two reduced-precision values into one is
ambiguous. Revisit if a record needs `{year}/{month}`.

Also unimplemented, for the same reason (no fixture): per-asset processing when
one Item carries templated entries with *different* chains. Today the Item's
`properties` carry the union, which is correct while records have a single
templated entry.

## 10. Data types stay format-native (decided)

Do **not** narrow CDH `data_type` to the Raster enum. The two STAC targets want
different vocabularies for the same field:

- `raster:bands[].data_type` — closed, numeric-only enum
- `table:columns[].type` — *"If using a file format with a type system (like
  Parquet), we recommend you use those types"*

The Raster enum has no `bool` (mask arrays), no `string`/`utf8` (the commonest
Parquet column), and no `datetime64`/`date32`/`decimal`. Pinning CDH to it would
make a Parquet string column inexpressible.

So CDH stays format-native and the encoder maps per target: an enum hit or alias
(`complex64` -> `cfloat32`) is used as-is, anything else degrades to `other` with
a warning — which also catches typos like `flaot32`. Classification class values get the same treatment: the extension requires an
integer, so anything else is dropped with a warning. The standard is narrowing
`classes[].values[].value` from `string|number|boolean` to `integer|string` —
boolean is a modelling error (a boolean raster stores 0/1, not true/false) and a
fractional class code is meaningless, but string stays for tabular categoricals,
which STAC has no classification concept for at all.

If the standard does add an enum, make it a superset (Raster enum plus `bool`,
`string`, `datetime`, `binary`, `decimal`), not the Raster enum itself.

## 11. Catalog documents for both formats

Each record generates its own output; nothing links them together.

- **STAC**: a root `Catalog` with `child` links to each Collection.
- **OGC Records**: the Crawlable Catalog class requires a Record Collection
  object describing the set, whose `conformsTo` contains
  `http://www.opengis.net/spec/ogcapi-records-1/1.0/conf/crawlable-catalog`.
  We satisfy `/req/crawlable-catalog/record` today and nothing else.

Both are the same shape of work - one pass over a directory of records - so
they should be decided together. The open question is whether this tool owns
catalog assembly or the pipeline does.

Related: `records.py` sets `conformsTo` to
`.../1.0/req/record-core`, but conformance identifiers use `/conf/`, and the
field is meant for *extensions* a record uses rather than the core class every
record satisfies. Either correct the URI or drop it until the `cgiar-cdh`
extension has an identifier (§12).

## 12. Publish a STAC extension schema for `cgiar-cdh:`

`cgiar-cdh:*` fields are emitted with no extension declared. That is legal STAC
but nothing documents or validates them - the gap that let a global bbox
fallback and a wrong classification placement survive unnoticed.

The existing `extensions/cdh/schema.json` in the standard describes the *input*
`cdh:` block, not the output fields, so it cannot be declared on a Collection.
Publishing a STAC-facing schema would make the fifth extension class a ~30 line
addition to `extensions.py` and validate those fields for the first time.

## 13. `cgiar-cdh:partition` replaces per-dimension field names (resolved)

Templated assets currently carry one field per dimension, named from whatever
the author called it: `cgiar-cdh:species`, `cgiar-cdh:technology`,
`cgiar-cdh:scenario`. The namespace is unbounded, nothing in the standard
defines those names, and a stac-geoparquet mirror grows a top-level column per
distinct dimension name in the catalogue - the sparse schema the spec warns
against.

Replaced by a single bounded field, at two levels:

| Placement | Value | Meaning |
|---|---|---|
| asset | `{crop: maize, technology: irrigated}` | this file's position on the axes |
| item `properties` | `{crop: [maize, rice], technology: [irrigated]}` | what this Item spans |

The Item form is what makes cube axes searchable: item properties become
top-level parquet columns, so this filters Items without splitting one per crop
- which would fuse in odc-stac and stackstac (see 9). Same field on COG items
and on partitioned-parquet assets, so one query shape covers both.

```sql
WHERE list_contains("cgiar-cdh:partition".species, 'buffalo')   -- glw4-2020-data
WHERE list_contains("cgiar-cdh:domain", 'climate')              -- the CMIP records
```

Known edge, accepted: the mapping infers as a Parquet **struct with one field
per dimension name**, so querying an axis absent from a *single* file raises
`BinderException` rather than returning empty. Reading several mirrors together
with `union_by_name=true` unifies the struct and the query works. A flat
`["crop=maize"]` list avoids the edge but is stringly-typed, and CQL2 queryables
would prefer it - revisit only if a STAC API is stood up (see 14 for the other
half of that decision).

`processing:software` has the same defect today, keyed on software *name*
(`STRUCT("glw4.py" VARCHAR, mapspamc VARCHAR, ...)`). Out of scope here, but the
same fix applies if it ever needs querying.

Needs a field definition in the standard, and it belongs in the STAC extension
schema of 12.

## 14. Spatially partitioned data -> one Item per partition

Hive-partitioned parquet collapses to a glob asset because the reader prunes on
the partition keys, not the catalogue: `crop={crop}/data.parquet` is one asset
at `crop=*/data.parquet`. That holds while the keys are cube axes, where every
partition shares a footprint.

It stops holding when the partitioning is *spatial*. Portolan partitions
GeoParquet by kdtree cell, and each cell has a real distinct bbox, so each is a
legitimate Item - they emit both, one Item per partition plus a collection-level
glob asset for bulk reads (`portolan_cli/partitioning.py`).

Deferred: no CDH record partitions spatially. When one does, the routing test is
the same as for time - a partition key naming a `dimensions[]` entry with
`type: spatial` has its own footprint and becomes an Item, everything else stays
a key in the glob. That reuses the mechanism 9 already established, so the open
question is only where the per-partition bboxes come from, since the authoring
record carries one bbox for the whole dataset.

## 15. Verifying the grid a record claims

A record declares one `spatial.crs` and one resolution, so two templated raster
entries are asserted to share a grid and the encoder puts them on one Item -
which is what lets `stackstac.stack(assets=[...])` combine them. Nothing checks
the assertion. This tool reads metadata and never opens a file, so a record
whose COGs actually differ in grid produces output that looks right and
resamples silently at read time.

`info` warns on the shape (more than one templated raster entry, and the
stronger signal of disjoint axes between them), which is as far as metadata
alone can go. Proving it needs the file headers: portolan reads them, at the
cost of `rasterio`/`rio-cogeo` in the dependency tree and network access to
remote assets.

Deferred rather than declined - the check belongs behind a flag on `validate`,
not in the encode path, so generation stays offline and dependency-light.

## 16. `mapping-stac.md` §4.5 no longer holds unconditionally (resolved in code)

The spec says a CDH record serializes to a STAC Collection. That is now true
only of a record with a spatial extent. A Collection's extent must be real
numbers - `[[null,null,null,null]]`, `[]` and `spatial: null` are all rejected
by the schema - so a non-spatial record could only be a Collection by claiming a
global bbox, which matches every spatial search.

An Item may carry a null geometry (RFC 7946 §3.2; `bbox` is then *prohibited*),
and the schema accepts it. So a record with no `spatial.bbox` encodes to one
unlocated Item and no Collection, for a wider catalogue to adopt. Everything a
Collection carried survives the move except `summaries`, whose two fields
(`cgiar-cdh:scenarios`, `cgiar-cdh:models`) become plain Item properties - and
therefore stac-geoparquet columns, which summaries never were.

§4.5 needs rewording to match.

## 17. `proj:code` is ahead of the readers (accepted)

PySTAC emits Projection extension **v2.0.0**, which renamed `proj:epsg` to
`proj:code`. stackstac 0.5.1 only reads `proj:epsg` - the string `proj:code`
appears nowhere in the package - so it fails with *"Cannot pick a common CRS"*
and asks for `epsg=`.

There is no way to satisfy both. The v2.0.0 schema **rejects** `proj:epsg`
alongside `proj:code`, so the fields cannot be emitted together, and PySTAC
translates `ext.proj.epsg = 4326` into `proj:code` - the old spelling is
unreachable through the object model. Downgrading would mean hand-writing
`extra_fields["proj:epsg"]` plus the v1.1.0 URI, which is exactly the
declaration-drifts-from-fields pattern `extensions.py` exists to avoid.

Accepted as-is: `proj:code` is spec-current and carries non-EPSG authorities
that an integer cannot. Consumers pass `epsg=4326` until stackstac catches up.

## 18. Grid geometry needs a pixel count, not a convention (deferred)

`proj:transform` is the affine that maps pixel (row, column) to CRS coordinates:
x-resolution, origin, and any rotation. With it, a reader knows the native grid
without being told - `stackstac.stack(items, epsg=4326)` needs no `resolution=`.

It looks derivable from `spatial.bbox` plus the `xy` (or `x` and `y`) resolution
value, and it was, briefly. Reverted: the arithmetic cannot tell whether the
bbox bounds the outer pixel **edges** or the pixel **centres**, and both
readings produce whole pixel counts, so no consistency check catches the
difference:

| authored as | bbox | derived shape | truth |
|---|---|---|---|
| edges | `[0,0,5,5]` @ 1° | `[5,5]` origin `(0,5)` | correct |
| centres | `[0,0,4,4]` @ 1° | `[4,4]` origin `(0,4)` | `[5,5]` origin `(-0.5,5.5)` |

Half a pixel is ~4.6 km at 1/12°, and `lon.min(), lon.max()` on a coordinate
array yields centre bounds - the likeliest way anyone produces a bbox. A silent
misregistration is worse than an absent field, so the encoder emits `proj:code`
alone and consumers pass `resolution=`.

Every raster tool reports **edges**, and every coordinate array is **centres**
(verified with the versions in the `atlas-geo` env):

| | reports |
|---|---|
| `rasterio src.bounds`, `rioxarray .rio.bounds()`, `gdalinfo` corners | edges |
| `rioxarray da.x`, netCDF/CF `lon` (CF: coords are cell centres) | centres |

So edges is effectively universal - no raster API returns centres, and GDAL
carries `AREA_OR_POINT=Area` as the default with `Point` reserved for genuinely
point-sampled grids. A centre-derived bbox only arises from computing min/max off
a coordinate array by hand, which is the natural move in xarray - and therefore
in this project's own Zarr pipeline. Both current records author
`[-180,-90,180,90]`, which is provably edges; a centre-derived global bbox at
1/12° would read `-179.958`, which is its own tell.

**What would unblock it**, in order of preference:

1. **A pixel count** on the spatial block (`shape: [rows, cols]`, or a size per
   axis). Combined with the bbox and the resolution it makes the convention
   *inferable* rather than assumed: `extent == count * res` means edges,
   `extent == (count - 1) * res` means centres. The encoder could then emit a
   correct transform for either, and refuse the records where neither holds.
2. **A stated convention** in the standard - one sentence defining `spatial.bbox`
   as bounding the outer pixel edges. Cheaper than it first looks: it codifies
   what every raster tool already produces rather than imposing a new rule, so
   compliance is the default and violating it takes deliberate effort. Still
   trusted rather than checked, but `info` can smell out the exception - a bbox
   sitting half a resolution inside a round number was almost certainly derived
   from coordinate centres.
3. An explicit transform field, which is the most precise and the least likely
   to be authored correctly by hand.

(1) is the only verifiable option, but (2) alone is defensible given how
uniform the tooling is. A full-globe bbox
is the one provable case today - centres at ±180 would be the same meridian and
centres at ±90 would put edges past the poles - but a rule that fires only for
global grids is a surprise to everyone else.

## 19. Declaring the CDH STAC extension (resolved)

`extensions.py` carries `CDHExtension`, in the same shape as the other four:
`ext()` to attach, `apply()` to set fields, so declaring the encoding schema and
populating `cgiar-cdh:*` are one action. Every such field goes through it now,
including the asset-level `partition` - applied on attach, since an asset
extension declares itself on the asset's *owner* and so needs one.

The schema is strict -

```json
"additionalProperties": false,
"patternProperties": {"^(?!cgiar-cdh:)": {}}
```

- so any `cgiar-cdh:` field it does not define is rejected. That is the point:
the standard is now a real check on our output, and it caught two things going
in.

**`cgiar-cdh:previous_version`** is gone. The extension does not define it, and
STAC says predecessor with the Version extension's `predecessor-version` link. A
URL becomes that link; a bare id warns and is dropped rather than invented into
a field nothing reads. It becomes a real link once a catalog layout gives ids an
href to resolve against (11). `deprecated` moved to the same extension, which
already owned it.

**`cgiar-cdh:spatial_resolution`** now carries only point and polygon reporting
units; grid spacing moved per 2.

Only **v0.3.0** publishes an encoding schema - the v0.2.0 URL is a 404 - and the
records author v0.3.0 too, so both ends now agree.

## 20. Partition files stay assets, against the precedent (decided)

A templated store or table expands to a glob asset plus every part, so a
40-crop Hive partition puts 41 assets on the Collection. No major catalogue
does this:

| | data assets on the Collection |
|---|---|
| Overture `division` | none - each parquet part is an **Item**, with a bbox and row count read from the file |
| Planetary Computer `eclipse` | one, pointing at a **directory** (`abfs://eclipse/Chicago/`) |
| PC `gbif`, `ms-buildings` | none - items only |

Both alternatives were considered and rejected for CDH:

- **Parts as Items** needs a footprint and row count per part. This tool never
  opens a file, and a CDH record carries one bbox for the whole dataset, so
  every part would claim the same extent - which fuses in the raster loaders
  (see 9). It becomes available if 14 ever lands.
- **The glob alone** is what `eclipse` does and it is cleaner, but it assumes
  the reader prunes for itself. CDH's audience includes people reaching for
  `read_parquet()` on one file, and an asset list they can click is the
  difference between adopting the catalogue and ignoring it.

So parts are enumerated deliberately, and the glob is listed first as the
canonical bulk read. Revisit if a record's part count makes the Collection
unreadable in a browser - distinct `roles` on the glob and the parts would let
a client collapse them without removing anything.

Sub-collections per format were rejected separately: one CDH record is one
dataset, and everything descriptive (`cube:dimensions`, themes, contacts,
`sci:doi`, license, providers) lives at record level. Children would either
duplicate it or lack it, and would carry identical extents because the record
has only one. Overture's collections are different *datasets*, not encodings
of one, so they are not precedent for it.

## 21. Disjoint boxes are one footprint, not several Items

`spatial.bbox` may list several boxes for disjoint coverage. The Collection
extent already reports `[union, box1, box2, ...]`, but an Item drew a single
polygon over the union - claiming the gaps between the boxes, which no data
covers. It now draws every box as a MultiPolygon, with `bbox` still the union
because RFC 7946 §5 defines it as the bounds of the geometry. The remaining
over-claim is the box alone, which is inherent to any footprint that is not a
rectangle.

Separate Items would be right when **different files cover different boxes** -
but the record cannot say which asset covers which box, and the common case is
the opposite: one asset with disjoint coverage (a global COG with nodata
between, a multi-country mosaic). Splitting that would repeat one href under
several footprints, and odc-stac or STACIT would read the same file once per
Item while mosaicking.

When genuinely different regions appear, the mechanism is a **spatial
dimension** the `href_template` expands over, which is 14 - not a binding from
`spatial.bbox[i]` to `data[j]`. That reuses the routing 9 established and gives
each region its own Item honestly, and it needs the per-region footprints that
only reading the files supplies.
