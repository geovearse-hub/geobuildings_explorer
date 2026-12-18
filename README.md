# GeoBuildings Explorer

A QGIS plugin for collecting building footprints, with an **English** and an **Arabic** (right-to-left) interface.

Pick an area on the map, extract the buildings from up to three open sources, merge them, and save or export the result.

## What it does

- **Area selection:** draw a polygon or rectangle, use the current map extent, a polygon layer, ready-made areas, or type coordinates.
- **Sources** (each can be switched on or off):
  - OpenStreetMap, through the Overpass API (several public servers, automatic fail-over).
  - Microsoft Global ML Building Footprints.
  - Google Open Buildings v3.
- **Merge and de-duplication** between sources, with a choice of which source wins.
- **Result:** a GeoPackage added to the QGIS project, live statistics, a preview, and export to GPKG, SHP, GeoJSON, CSV or FileGDB (when the installed GDAL can write it).
- **Map:** the selected area is shown over Esri World Imagery, with a switch to a dark map.
- **Languages:** English and Arabic. The language follows QGIS by default (Arabic when QGIS runs in Arabic, English otherwise); change it under *Extraction settings > Interface language*. It applies at once and keeps your area, settings and results; the layout mirrors with the language.

If one source fails, the others still finish and you get a partial result with a clear warning.

## Requirements

- QGIS 3.28 or newer (Qt5 or Qt6 builds).
- An internet connection. Downloads use the QGIS network settings, so the QGIS proxy configuration applies.
- No extra Python packages.

## Install

- From the QGIS plugin manager: search for *GeoBuildings Explorer* (enable "Show also experimental plugins" while the plugin is flagged experimental).
- Or: *Plugins > Manage and Install Plugins > Install from ZIP*, then choose the zip file.

Open it from the toolbar icon or the *Plugins* menu.

## Network use

The plugin contacts only the services below, and only while you extract data or display the map:

| Purpose | Service |
| --- | --- |
| OpenStreetMap buildings | Public Overpass API servers |
| Microsoft footprints | The public Microsoft building-footprints dataset files |
| Google footprints | The public Google Open Buildings v3 dataset files |
| Map background | Esri World Imagery tiles (attribution is shown on the map) |

Downloaded dataset files are cached in the `geobuildings_cache` folder of your QGIS profile (7 days; 30 days for Google). Nothing is uploaded and no usage data is collected.

## Data licenses

- OpenStreetMap: ODbL, (c) OpenStreetMap contributors.
- Microsoft Global ML Building Footprints: CDLA Permissive 2.0 (AI-derived, see the confidence field).
- Google Open Buildings v3: CC BY-4.0 and ODbL (AI-derived, see the confidence field).
- Esri World Imagery is used for display only; check Esri's terms of use before wider use.

You are responsible for following each dataset's license and attribution rules when you reuse the output.

## Development

```
geobuildings_explorer/   the plugin (this folder is what gets zipped)
tests/                   unit tests and tests that run inside a real QGIS
scripts/package.py       validates the plugin and builds the upload zip
```

- `python tests/unit_core.py` runs the pure-Python checks (no QGIS needed).
- The other `tests/qgis_*.py` scripts need the QGIS Python environment (for example the OSGeo4W shell on Windows).
- `python scripts/package.py` checks the plugin against the QGIS repository rules and writes `dist/geobuildings_explorer.zip`.

Layout: `core/` holds the pure logic (areas, OSM/Microsoft/Google sources, merge, statistics), `qgis_bridge/` is the only code that talks to the QGIS API, and `ui/` holds the Qt interface.

## License

GPL-2.0-or-later (see `LICENSE`). The bundled IBM Plex Sans Arabic fonts are under the SIL Open Font License 1.1 (`geobuildings_explorer/resources/fonts/OFL.txt`).

Author: Khaled Ahmed Elserafy.
