# Roadmap / suggested issues

The STAC and OGC API - Records encoders cover the core crosswalk plus the
Datacube, Classification, Raster, Projection, Processing, Themes, Climate and
Scientific extensions. STAC output validates against the official schemas
(`test_pystac_schema_validation` passes with network). The items below are the
remaining `TODO(crosswalk)` markers plus decisions the team should confirm.

## 1. Table extension for tabular data

`spec/mapping-stac.md` §4.4: tabular data should use the Table Extension
(`table:columns`), and `spatial.geometry_column` maps to
`table:primary_geometry`. `joins[]` entries should emit a link to each `target`
with the `left_fields`/`right_fields` pairing carried as `cgiar-cdh:` link
fields. This is also the branch that connects to the deferred **DataPackage**
output, since both describe columnar data.

- Add `variables`-as-columns encoding when `resource_type`/media type is tabular.
- Detect tabular vs array data to choose Table vs Datacube.

## 2. `spatial.resolution` -> cube grid `step`

`spatial.resolution[]` grid entries (`xy`, `x`, `y`) should derive
`cube:dimensions[].step` (with `unit`/`reference_system`) on the spatial grid
dimensions. Today the full list is emitted as `cgiar-cdh:spatial_resolution`
only; the lat/lon grid dimensions themselves are not synthesized because they
are not authored in `dimensions[]`.

## 3. OGC Records: `dct:spatial` and `dcat:inSeries`

Per the crosswalk, `spatial.geography[]` -> `properties["dct:spatial"]` (place
IRIs, GeoDCAT) and `series` -> `properties["dcat:inSeries"]` (DCAT 3 dataset
series). Neither is emitted yet.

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

Note: pystac 1.14.3's validator does not evaluate the `oneOf` (Item vs
Collection) branch in newer extension schemas correctly, so the test path uses
`validate_dict`; direct `jsonschema` validation against the Collection branch
also passes. Worth revisiting if pystac is upgraded.

## 6. Extension versions must support Collections (for Brayden)

`mapping-stac.md` places several extension fields at the **Collection** level,
but not every extension version validates Collections. During implementation we
had to pin:

- **datacube** `v2.3.0` (v2.2.0 was Items-only)
- **processing** `v1.2.0` (v1.1.0 was Items-only)

The standard should fix the extension versions it targets so authors and tools
stay aligned. Verify the other pinned versions (`raster`, `projection`,
`classification`, `file`, `themes`) against future STAC updates too.

## 7. Assumptions to confirm with the team

Two encoder decisions were made pragmatically and should be validated against
the standard's intent:

- **`file:size` units.** Human strings like `"500 MB"` are parsed as *decimal*
  bytes (500 x 1,000,000), not binary (1,024^2), and non-parseable values are
  omitted rather than guessed. Consider requiring integer bytes in the authoring
  YAML to remove the ambiguity.
- **Variable `dimensions` default.** When a `variables[]` entry omits
  `dimensions`, the encoder emits `dimensions: []` (Datacube requires the field)
  rather than assuming the variable spans all cube dimensions. Confirm whether an
  empty list or the full dimension set is the intended default.
