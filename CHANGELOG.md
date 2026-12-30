# Changelog

## 0.8.0
- Optional 3D view page: block model in the QGIS 3D map view from recorded heights, floor counts or a default.
- Realistic textured styles: facades with windows (red brick, render with balconies, stone, glass, or a mix) and concrete or tile roofs; original textures in `resources/textures`.
- Brick, white, night, by-height and by-source styles; guessed heights can be greyed out.
- Display quality: low (plain colours), medium (textures and sun shadows), high (sharper shadows and ambient occlusion).
- Fixed during live testing in QGIS 3.44 and 4.4: rebuilding the 3D view (or re-extracting while it is open) no longer closes QGIS; the tour films the view that was built instead of opening an unlit one; a closed view is shown again; walls and roofs are no longer washed out; video titles stay inside the picture with Windows display scaling.
- Cinematic presentation: three camera tours, playable in the 3D view or recorded as a Motion-JPEG AVI (no extra software) with area name, building count and developer titles.
- Optional random floor counts (your range) for buildings of unknown height; the same building keeps its value between runs.
- The model is saved as `<output>_3D.gpkg`.

## 0.7.1
- Marked as stable (no longer experimental). No functional changes.

## 0.7.0
- New source: **Overture Maps Buildings**. It merges OpenStreetMap, Esri Community Maps and machine-learning footprints (Microsoft, Google and others) into one de-duplicated layer, with building height and floor count where known and a stable ID per building. Only the area you choose is read, straight from the public GeoParquet files of the newest release (found automatically), through the GDAL that ships with QGIS. It needs GDAL 3.10 or newer built with the Parquet driver; when this QGIS cannot do that, the source says so in plain words and the other sources keep working.
- Overture is read from the one or two data files that cover your area, found through Overture's own file catalogue, instead of opening all ~300 files of the release. The catalogue is read through QGIS' own network stack (as a browser does), and each small file is retried up to four times. If it still cannot be read, Overture stops with a message naming the file and the reason instead of scanning the whole release; the other sources are unaffected. Stop now answers within a second at any stage, the log says every 20 seconds which step it is waiting for, and a connection that sends nothing for 30 seconds is dropped and retried.
- The merge keeps the OpenStreetMap polygon first, then Overture, then Microsoft and Google; a kept building inherits a missing height or confidence from the duplicate that is dropped. The confidence limit applies to the Overture footprints that carry a confidence score.
- The QGIS proxy settings are passed to GDAL for the Overture read.
- Source logos: each source card shows the logo of its source (OpenStreetMap, Overture Maps, Microsoft, Google) on a white tile. The files are in `resources/logos/` (`osm`, `overture`, `microsoft`, `google` as PNG or SVG) and can be replaced; without a file, or with an unreadable one, the card keeps its plain icon. Empty margins of a raster logo are cut away when it is drawn (the file is not changed).
- Source cards are shown two per row. The recent-jobs list on the dashboard names the sources the job really used (it always said OpenStreetMap before). Long IDs are shortened in the preview table.

## 0.6.0
- English interface next to the Arabic one. The language follows QGIS by default (Arabic when QGIS runs in Arabic, English otherwise) and is flipped with one button in the window header; it applies immediately and keeps the current area, settings and results. The layout mirrors with the language, and the `type` attribute of exported buildings follows it.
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
