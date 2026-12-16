"""GeoBuildings Explorer - QGIS plugin entry point.

Copyright (C) 2026 Khaled Ahmed Elserafy.
Licensed under the GNU General Public License, version 2 or (at your option) any later version
(SPDX: GPL-2.0-or-later); see the LICENSE file. The bundled IBM Plex Sans Arabic fonts are under the
SIL Open Font License 1.1 (resources/fonts/OFL.txt).
"""


def classFactory(iface):  # noqa: N802  (name required by QGIS)
    from .plugin import GeoBuildingsPlugin
    return GeoBuildingsPlugin(iface)
