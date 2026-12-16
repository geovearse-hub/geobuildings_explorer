# Tests

- `python tests/unit_core.py` - pure-Python checks of the core logic (no QGIS, no network).
- `python tests/behavior.py` - interface behaviour with a small Qt shim (`GB_QT=5` or `GB_QT=6`, `QT_QPA_PLATFORM=offscreen`; put `tests/shim` on `PYTHONPATH`).
- `tests/qgis_*.py` - run inside the QGIS Python environment (for example the OSGeo4W shell on Windows, with `QT_QPA_PLATFORM=offscreen`). They start a headless QGIS and talk to local fake servers (`fake_overpass.py`); they never touch the real data services.
