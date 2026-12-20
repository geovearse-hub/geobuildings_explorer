# Tests

- `python tests/unit_core.py` - pure-Python checks of the core logic (no QGIS, no network).
- `python tests/behavior.py` - interface behaviour with a small Qt shim (`GB_QT=5` or `GB_QT=6`, `QT_QPA_PLATFORM=offscreen`; put `tests/shim` on `PYTHONPATH`).
- `python tests/i18n_ui.py` - English and Arabic interface checks with the same shim (every page has no text of the other language; the language switch keeps session and settings).
- `python tests/overture_fixture.py OUT_DIR` - writes a small stand-in for the Overture release (GeoParquet with the real columns; needs `pyarrow` and `shapely`). `tests/fake_s3.py` serves it as the public bucket on 127.0.0.1.
- `tests/qgis_*.py` - run inside the QGIS Python environment (for example the OSGeo4W shell on Windows, with `QT_QPA_PLATFORM=offscreen`). They start a headless QGIS and talk to local fake servers (`fake_overpass.py`); they never touch the real data services.

`qgis_overture_test.py OUT_DIR [FIXTURE_DIR]` reads that stand-in through GDAL's Parquet driver and the real plugin window (release discovery, bbox filtering, errors, the QGIS proxy handed to GDAL); it needs GDAL 3.10+ with Parquet and makes no network request outside 127.0.0.1.

`qgis_i18n_test.py` runs a full extraction and export with the English interface, then switches to Arabic and back. The other `qgis_*` suites assert Arabic texts and pin the language with `GB_LANG=ar` (their default).

`qgis_logo_test.py [OUT_DIR]` checks the optional source logos on the cards with temporary PNG/SVG files (shown, fitted, damaged file falls back to the icon); it needs no network and no GDAL Parquet.
