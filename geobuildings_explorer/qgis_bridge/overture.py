"""Reads the Overture Maps buildings with GDAL's Parquet driver. GDAL ships with QGIS, so nothing has to be installed, but the
Parquet driver is an optional part of GDAL and old GDAL versions would scan the whole world: `OvertureReader.check()` says plainly
when this QGIS cannot do it, and the other sources keep working.

GDAL talks to the network itself, not through QGIS' network manager, so the proxy that QGIS uses is handed to it explicitly
(`qgis_proxy_options`). No error handler or exception mode is switched on globally: other plugins share the same GDAL.
"""
from __future__ import annotations

import contextlib
from typing import Callable, Dict, Iterator, Optional, Tuple

from ..core import overture
from ..core.i18n import tr

try:
    from osgeo import gdal, ogr
except ImportError:           # a QGIS without the GDAL Python bindings
    gdal = ogr = None

AWS_SCOPE = "/vsis3/" + overture.BUCKET         # the AWS_* options apply to this bucket only, in every GDAL thread
HTTP_OPTIONS = {"GDAL_HTTP_CONNECTTIMEOUT": "30", "GDAL_HTTP_TIMEOUT": "180", "GDAL_HTTP_MAX_RETRY": "4", "GDAL_HTTP_RETRY_DELAY": "3"}
CHECK_EVERY = 500


def qgis_proxy_options() -> Dict[str, str]:
    """GDAL's names for the HTTP proxy configured in QGIS (Settings > Options > Network); {} when there is none."""
    try:
        from qgis.core import QgsNetworkAccessManager
        from qgis.PyQt.QtNetwork import QNetworkProxy
        proxy = QgsNetworkAccessManager.instance().fallbackProxy()
        http = getattr(QNetworkProxy, "HttpProxy", None) or QNetworkProxy.ProxyType.HttpProxy
        if proxy.type() != http or not proxy.hostName():
            return {}
        options = {"GDAL_HTTP_PROXY": "%s:%d" % (proxy.hostName(), proxy.port())}
        if proxy.user():
            options["GDAL_HTTP_PROXYUSERPWD"] = "%s:%s" % (proxy.user(), proxy.password())
        return options
    except Exception:     # noqa: BLE001 - a proxy lookup must never stop the read; GDAL still honours HTTPS_PROXY from the environment
        return {}


@contextlib.contextmanager
def _config(scoped: Dict[str, str], plain: Dict[str, str]):
    """Sets the GDAL options for the length of a read and puts every one of them back afterwards."""
    old = {k: gdal.GetConfigOption(k) for k in plain}
    for k, v in scoped.items():
        gdal.SetPathSpecificOption(AWS_SCOPE, k, v)
    for k, v in plain.items():
        gdal.SetConfigOption(k, v)
    gdal.PushErrorHandler("CPLQuietErrorHandler")      # errors are read back with GetLastErrorMsg and reported in the plugin's own log
    try:
        yield
    finally:
        gdal.PopErrorHandler()
        for k in scoped:
            gdal.SetPathSpecificOption(AWS_SCOPE, k, None)
        for k, v in old.items():
            gdal.SetConfigOption(k, v)


def _listing():
    """Names in the releases folder; None when it cannot be listed (the caller falls back to a known release)."""
    try:
        return gdal.ReadDir(overture.RELEASES_PATH)
    except RuntimeError:
        return None


def _value(feature, i):
    """A field of the feature, None when the column is missing from this release or the value is null."""
    return feature.GetField(i) if i is not None and feature.IsFieldSetAndNotNull(i) else None


class OvertureReader:
    """`read(bbox, log, cancelled)` yields the rows described in core/overture.py for the buildings that touch `bbox`."""

    def __init__(self, options: Optional[Dict[str, str]] = None, release: str = "", proxy: Optional[Callable[[], Dict[str, str]]] = None):
        self.options = dict(options or {})      # extra GDAL options; the tests point AWS_S3_ENDPOINT at a local server
        self.release = release                  # a fixed release instead of the newest one (tests)
        self._proxy = qgis_proxy_options if proxy is None else proxy

    # ------------------------------------------------------------------ what this QGIS can do
    @staticmethod
    def check() -> None:
        if gdal is None or ogr is None:
            raise overture.Unavailable(tr("نسخة QGIS هذه لا تتضمن وحدة GDAL لبايثون، فلا يمكنها قراءة بيانات Overture. استخدم المصادر الأخرى."))
        if int(gdal.VersionInfo() or 0) < overture.MIN_GDAL:
            raise overture.Unavailable(tr("إصدار GDAL في QGIS (%s) أقدم من %s، وهو لازم لقراءة بيانات Overture بسرعة. حدّث QGIS أو استخدم المصادر الأخرى.")
                                       % (gdal.VersionInfo("RELEASE_NAME"), overture.MIN_GDAL_TEXT))
        if ogr.GetDriverByName("Parquet") is None:
            raise overture.Unavailable(tr("نسخة GDAL في QGIS مبنية بلا مشغّل Parquet، وهو لازم لقراءة بيانات Overture. استخدم نسخة QGIS تدعمه أو المصادر الأخرى."))

    @classmethod
    def available(cls) -> bool:
        try:
            cls.check()
            return True
        except overture.Unavailable:
            return False

    # ------------------------------------------------------------------ reading
    def _options(self) -> Tuple[Dict[str, str], Dict[str, str]]:
        scoped = {"AWS_NO_SIGN_REQUEST": "YES", "AWS_REGION": "us-west-2"}
        plain = dict(HTTP_OPTIONS)
        plain.update(self._proxy())
        for k, v in self.options.items():
            (scoped if k.startswith("AWS_") else plain)[k] = v
        return scoped, plain

    def read(self, bbox, log: Callable[[str, str], None], cancelled: Callable[[], bool]) -> Iterator[dict]:
        self.check()
        scoped, plain = self._options()
        with _config(scoped, plain):
            gdal.VSICurlPartialClearCache(AWS_SCOPE)          # GDAL caches listings and ranges for the whole QGIS session: a new release must be seen
            release = self.release or overture.newest_release(_listing())
            if not release:
                release = overture.FALLBACK_RELEASE
                log("warning", tr("Overture: تعذّرت قراءة قائمة الإصدارات، سأستخدم الإصدار %s.") % release)
            log("info", tr("Overture: قراءة الإصدار %s.") % release)
            gdal.ErrorReset()
            try:
                ds = gdal.OpenEx(overture.dataset_path(release), gdal.OF_VECTOR | gdal.OF_READONLY, allowed_drivers=["Parquet"])
                layer = ds.GetLayer(0) if ds is not None else None
            except RuntimeError as exc:                        # GDAL with exceptions switched on (by another plugin, or GDAL 4)
                raise overture.ReadError(str(exc))
            if layer is None:
                driver = ogr.GetDriverByName("Parquet")
                if driver is not None and driver.GetMetadataItem("ARROW_DATASET") != "YES":      # the real cause, when that is what is missing
                    raise overture.Unavailable(tr("مشغّل Parquet في GDAL داخل QGIS لا يقرأ مجلداً كاملاً من الملفات (Arrow Dataset)، وهذا لازم لبيانات Overture. "
                                                  "استخدم نسخة QGIS تدعمه أو المصادر الأخرى."))
                raise overture.ReadError(gdal.GetLastErrorMsg() or tr("تعذّر فتح بيانات الإصدار %s") % release)
            try:
                yield from self._rows(layer, bbox, cancelled)
            finally:
                layer = ds = None

    @staticmethod
    def _rows(layer, bbox, cancelled) -> Iterator[dict]:
        defn = layer.GetLayerDefn()
        index = {defn.GetFieldDefn(i).GetName(): i for i in range(defn.GetFieldCount())}
        if "id" not in index:
            raise overture.ReadError(tr("أعمدة بيانات Overture ليست كما هو متوقع؛ ربما تغيّر مخطط البيانات."))
        layer.SetIgnoredFields([name for name in index if name not in overture.FIELDS])      # names, roofs, facades... are never decoded
        west, south, east, north = bbox
        layer.SetSpatialFilterRect(west, south, east, north)
        slot = {name: index.get(name) for name in overture.FIELDS}
        gdal.ErrorReset()
        n = 0
        while True:
            try:
                feature = layer.GetNextFeature()
            except RuntimeError as exc:
                raise overture.ReadError(str(exc))
            if feature is None:
                break
            n += 1
            if n % CHECK_EVERY == 0 and cancelled():
                return
            geometry = feature.GetGeometryRef()
            if geometry is None:
                continue

            yield {"id": _value(feature, slot["id"]), "wkb": bytes(geometry.ExportToIsoWkb()), "class": _value(feature, slot["class"]),
                   "subtype": _value(feature, slot["subtype"]), "height": _value(feature, slot["height"]),
                   "num_floors": _value(feature, slot["num_floors"]), "sources": _value(feature, slot["sources"]),
                   "underground": bool(_value(feature, slot["is_underground"]))}
        if gdal.GetLastErrorType() >= gdal.CE_Failure:
            raise overture.ReadError(gdal.GetLastErrorMsg())
