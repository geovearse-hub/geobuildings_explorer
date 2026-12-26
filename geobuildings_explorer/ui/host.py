"""What the interface needs from the host application.

`Host` is the do-nothing version used when the interface runs outside QGIS (tests, screenshots).
`qgis_bridge.host.QgisHost` is the real implementation and is the only code that touches the QGIS API.
"""
from __future__ import annotations

from typing import Callable, List, Optional, Tuple

from ..core.aoi import Aoi
from ..core.job import JobState
from ..core.i18n import tr


class Host:
    available = False

    def start_pick(self, mode: str, on_done: Callable[[Aoi], None], on_cancel: Callable[[], None]) -> bool:
        return False

    def canvas_extent_aoi(self) -> Optional[Aoi]:
        return None

    def polygon_layers(self) -> List[Tuple[str, str]]:
        return []

    def aoi_from_layer(self, layer_id: str) -> Tuple[Optional[Aoi], Optional[str]]:
        return None, None

    def show_aoi(self, aoi: Aoi, zoom: bool = False) -> None:
        pass

    def clear_aoi(self) -> None:
        pass

    extracting = False

    def start_extraction(self, request, job: JobState, on_update: Callable[[], None],
                         on_finished: Callable[[JobState], None]) -> bool:
        return False

    def stop_extraction(self) -> None:
        pass

    def export_formats(self):
        return {"gpkg", "shp", "geojson", "gdb", "csv"}

    def export_result(self, result, fmt, path, layer_name, epsg, settings, add_to_map):
        return None, tr("التصدير يعمل داخل QGIS فقط.")

    def build_3d(self, result, settings):
        """Returns (info, error_text); info has path, crs_changed and opened."""
        return None, tr("العرض ثلاثي الأبعاد يعمل داخل QGIS فقط.")

    def start_tour(self, preset, seconds, record, titles, on_done):
        """Returns an error text, or None when the tour started."""
        return tr("العرض ثلاثي الأبعاد يعمل داخل QGIS فقط.")

    def stop_tour(self):
        pass

    def locale_name(self) -> str:
        """The language the host application runs in, such as 'ar_EG'; empty means the system language."""
        return ""

    def network_manager(self):
        """A QNetworkAccessManager for map tiles (QGIS' own, so proxy and cache apply); None when there is none."""
        return None

    def shutdown(self) -> None:
        pass
