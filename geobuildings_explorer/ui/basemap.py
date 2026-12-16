"""Satellite background (Esri World Imagery) for the map widgets.

One shared service: it loads 256 px tiles through the network manager the host provides (QGIS' own, so the user's proxy and
disk cache apply), keeps the decoded tiles in memory and tells the maps to repaint. Without a network manager (tests,
screenshots, preview build) it stays unavailable and the maps keep their dark look."""
from __future__ import annotations

import logging
import time
from collections import OrderedDict

from qgis.PyQt.QtCore import QObject, QSettings, QTimer, QUrl, pyqtSignal
from qgis.PyQt.QtGui import QPixmap
from qgis.PyQt.QtNetwork import QNetworkRequest

from ..core import tiles

_log = logging.getLogger(__name__)

URL = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
ATTRIBUTION = "Esri, Maxar, Earthstar Geographics"
MAX_ZOOM = 19
KEEP_TILES = 300
RETRY_AFTER_S = 20.0
SETTING = "GeoBuildingsExplorer/basemap_satellite"


class Basemap(QObject):
    changed = pyqtSignal()        # the on/off choice or availability changed
    tile_ready = pyqtSignal()     # something new to draw (coalesced)

    def __init__(self):
        super().__init__()
        self.manager = None
        self.url = URL
        self.enabled = False
        self._tiles: "OrderedDict[tuple, QPixmap]" = OrderedDict()
        self._pending = set()
        self._replies = {}
        self._failed = {}
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(70)
        self._timer.timeout.connect(self.tile_ready.emit)

    # ---------------------------------------------------------------- setup
    @property
    def available(self) -> bool:
        return self.manager is not None

    def attach(self, manager) -> None:
        """`manager` is a QNetworkAccessManager (None keeps the service off). Restores the user's last choice."""
        self.manager = manager
        if manager is None:
            self.enabled = False
        else:
            try:
                self.enabled = str(QSettings().value(SETTING, "true")).lower() != "false"
            except Exception:  # noqa: BLE001
                self.enabled = True
        self.changed.emit()

    def set_enabled(self, on: bool) -> None:
        on = bool(on) and self.available
        if on == self.enabled:
            return
        self.enabled = on
        try:
            QSettings().setValue(SETTING, "true" if on else "false")
        except Exception as exc:  # noqa: BLE001  (a settings failure must never break the map)
            _log.debug("could not save the map background choice: %s", exc)
        self.changed.emit()

    # ---------------------------------------------------------------- tiles
    def peek(self, z: int, x: int, y: int):
        """A tile already in memory (no request)."""
        key = (z, x, y)
        pm = self._tiles.get(key)
        if pm is not None:
            self._tiles.move_to_end(key)
        return pm

    def tile(self, z: int, x: int, y: int):
        """The decoded tile, or None while it is on its way (the request starts at once)."""
        pm = self.peek(z, x, y)
        if pm is None and self.manager is not None:
            self._request((z, x, y))
        return pm

    def recently_failed(self, z: int, x: int, y: int) -> bool:
        t = self._failed.get((z, x, y))
        return t is not None and time.time() - t < RETRY_AFTER_S

    def _request(self, key) -> None:
        if key in self._pending or self.recently_failed(*key):
            return
        self._pending.add(key)
        request = QNetworkRequest(QUrl(tiles.fill_url(self.url, *key)))
        request.setRawHeader(b"User-Agent", b"GeoBuildingsExplorer (QGIS plugin)")
        request.setAttribute(QNetworkRequest.Attribute.CacheLoadControlAttribute, QNetworkRequest.CacheLoadControl.PreferCache)
        reply = self.manager.get(request)
        # The reply is kept here and the slot does not mention it: a lambda that captures the reply forms a reference
        # cycle, the garbage collector may then drop the connection, and the tile would stay "pending" for ever.
        self._replies[key] = reply
        reply.finished.connect(lambda k=key: self._done(k))

    def _done(self, key) -> None:
        self._pending.discard(key)
        reply = self._replies.pop(key, None)
        if reply is None:
            return
        pm = QPixmap()
        ok = reply.error() == reply.NetworkError.NoError and pm.loadFromData(bytes(reply.readAll()))
        reply.deleteLater()
        if ok and not pm.isNull():
            self._tiles[key] = pm
            self._failed.pop(key, None)
            while len(self._tiles) > KEEP_TILES:
                self._tiles.popitem(last=False)
        else:
            self._failed[key] = time.time()
        if not self._timer.isActive():          # coalesce, but never postpone: steady arrivals must still repaint
            self._timer.start()


_shared = None


def basemap() -> Basemap:
    global _shared
    if _shared is None:
        _shared = Basemap()
    return _shared
