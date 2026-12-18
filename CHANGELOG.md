# Changelog

## 0.6.0
- English interface next to the Arabic one. The language follows QGIS by default (Arabic when QGIS runs in Arabic, English otherwise) and can be changed under Extraction settings > Interface language; it applies immediately and keeps the current area, settings and results. The layout mirrors with the language, and the `type` attribute of exported buildings follows it.
- Fixed the ambiguous variable name reported by the repository's informational Flake8 check.

## 0.5.5
- Passes the QGIS plugin repository's Qt6 check (a QGIS enum is now looked up by name). The plugin was also run end to end on QGIS 3.44 and QGIS 4.4.

## 0.5.4
- Passes the QGIS plugin repository's automated security scan: SHA-256 cache file names, a built-in generator instead of the `random` module for the demo map, logged (not silent) settings errors, escaped text-direction marks in the source.

## 0.5.3
- Satellite background (Esri World Imagery) behind the selected area in the plugin map, with a dark/satellite switch, source attribution and a fallback when tiles cannot load.

## 0.5.2
- A failing source no longer discards the others: partial result with a warning.
- OpenStreetMap runs first; failing Overpass servers are named with what they answered; busy servers are skipped before waiting.

## 0.5.1
- Faster Google and Microsoft downloads (parallel byte ranges, per-chunk retries, speed and time left in the log).
- OpenStreetMap quick check for empty or sparse areas, request deadlines and waiting notices.

## 0.5.0
- Google Open Buildings v3 source, three-source merge, download size guard.

## 0.4.0
- Microsoft Global ML Building Footprints source, merging and de-duplication, confidence field.

## 0.3.0
- OpenStreetMap extraction (Overpass), GeoPackage output, live statistics, preview and export.

## 0.2.0
- Area selection on the map canvas.

## 0.1.0
- Arabic right-to-left interface.
