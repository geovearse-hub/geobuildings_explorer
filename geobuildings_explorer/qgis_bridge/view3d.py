"""Builds the 3D block model in QGIS: a GeoPackage layer with a height per building, a 3D style and a 3D map view."""
from __future__ import annotations

import math
import os

from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsFillSymbol,
                       QgsGeometry, QgsMessageLog, QgsProject, QgsProperty, QgsPropertyCollection, QgsReadWriteContext,
                       QgsRuleBasedRenderer, QgsVector3D,
                       QgsVectorFileWriter, QgsVectorLayer)
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import QDockWidget
from qgis.PyQt.QtXml import QDomDocument

from ..core import view3d
from ..core.i18n import tr
from . import writer

try:  # some QGIS builds ship without the 3D module
    from qgis import _3d
except ImportError:  # pragma: no cover
    _3d = None

WALLS, ROOF = 1, 2
VIEW_NAME = "GeoBuildings 3D"
TEXTURE_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "resources", "textures")


def available() -> bool:
    return _3d is not None


def utm_epsg(lon: float, lat: float) -> int:
    """Metric CRS around a point, so that heights and footprints share one unit."""
    zone = min(60, max(1, int((lon + 180) // 6) + 1))
    return (32600 if lat >= 0 else 32700) + zone


def model_path(output_path: str) -> str:
    base = os.path.splitext(os.path.expanduser(output_path.strip()))[0] or os.path.expanduser("~/GeoBuildings/Buildings")
    return base + "_3D.gpkg"


def write_model(result, path: str, floor_h: float, default_h: float, random_range=None) -> QgsVectorLayer:
    """Writes the footprints in UTM with h_m (metres) and h_src (data / floors / default / random) and returns the layer."""
    lon, lat = result.buildings[0].centroid
    crs = QgsCoordinateReferenceSystem.fromEpsgId(utm_epsg(lon, lat))
    xform = QgsCoordinateTransform(QgsCoordinateReferenceSystem.fromEpsgId(4326), crs, QgsProject.instance().transformContext())
    fields = writer.QgsFields()
    for name, kind in (("id", "s"), ("source", "s"), ("h_m", "d"), ("h_src", "s"), ("tex", "i")):
        fields.append(writer._field(name, kind))
    folder = os.path.dirname(path)
    try:
        if folder:
            os.makedirs(folder, exist_ok=True)
    except OSError as exc:
        raise writer.WriteError(tr("تعذّر إنشاء المجلد: %s") % exc)
    writer.remove_stale_layers(path, "Buildings_3D")
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.layerName, options.fileEncoding = "GPKG", "Buildings_3D", "UTF-8"
    multi = writer._enum(Qgis, ("WkbType", "MultiPolygon"), "MultiPolygon")
    out = QgsVectorFileWriter.create(path, fields, multi, crs, QgsProject.instance().transformContext(), options)
    if out.hasError() != QgsVectorFileWriter.WriterError.NoError:
        raise writer.WriteError(tr("تعذّر إنشاء الملف. تأكد أن المسار قابل للكتابة وأن الملف غير مفتوح في برنامج آخر. %s") % out.errorMessage())
    for b in result.buildings:
        feature = QgsFeature(fields)
        h, src = view3d.height_of(b.height_m, b.levels, floor_h, default_h, random_range, b.id)
        feature.setAttributes([b.id, b.source, round(h, 2), src, view3d.facade_of(b.id)])
        geometry = QgsGeometry.fromWkt(writer._wkt(b))
        geometry.transform(xform)
        feature.setGeometry(geometry)
        if not out.addFeature(feature):
            raise writer.WriteError(tr("فشلت كتابة أحد المباني: %s") % out.errorMessage())
    del out
    return writer.make_layer(path, "gpkg", "Buildings_3D", VIEW_NAME)


def _material(paint: str, floor_h: float):
    """A plain colour, or a facade/roof texture tiled in metres."""
    if paint.startswith("tex:"):
        name = paint[4:]
        material = _3d.QgsPhongTexturedMaterialSettings()
        material.setDiffuseTexturePath(os.path.join(TEXTURE_DIR, name + ".png"))
        material.setTextureScale(1.0 / (view3d.TEXTURES[name][1] or floor_h))    # one wall tile = one floor
        material.setTextureRotation(180)      # QGIS hands the image to OpenGL top row first; this puts it upright
        material.setAmbient(QColor("#3c3c3c"))
    else:
        material = _3d.QgsPhongMaterialSettings()
        material.setDiffuse(QColor(paint))
        material.setAmbient(QColor(paint).darker(180))
    material.setSpecular(QColor("#000000"))      # a glossy highlight washes flat roofs out
    return material


def _symbol(paint: str, face: int, floor_h: float = 3.0):
    """An extruded polygon that shows only the walls or only the roof, so each takes its own material."""
    symbol = _3d.QgsPolygon3DSymbol()
    material = _material(paint, floor_h)
    base = QColor(view3d.plain_colour(paint))
    if hasattr(symbol, "setMaterialSettings"):
        symbol.setMaterialSettings(material)
    else:  # QGIS older than 3.36
        symbol.setMaterial(material)
    if hasattr(symbol, "setExtrusionFaces"):       # QGIS 4
        symbol.setExtrusionFaces(Qgis.ExtrusionFace.Walls if face == WALLS else Qgis.ExtrusionFace.Roof)
    else:
        symbol.setRenderedFacade(face)
    if face == ROOF:
        symbol.setEdgesEnabled(True)
        symbol.setEdgeColor(base.darker(220))
    scoped = getattr(_3d.QgsPolygon3DSymbol, "Property", None)
    key = getattr(scoped, "ExtrusionHeight", None) if scoped else None
    if key is None:
        key = _3d.QgsPolygon3DSymbol.PropertyExtrusionHeight
    properties = QgsPropertyCollection()
    properties.setProperty(key, QgsProperty.fromExpression('"h_m"'))
    symbol.setDataDefinedProperties(properties)
    return symbol


def style(layer: QgsVectorLayer, style_key: str, mark_estimated: bool, floor_h: float = 3.0,
          textures: bool = True) -> None:
    rows = view3d.classes(style_key, mark_estimated)
    if not textures:
        rows = [(k, f, view3d.plain_colour(w), view3d.plain_colour(r)) for k, f, w, r in rows]
    root2d = QgsRuleBasedRenderer.Rule(None)
    root3d = _3d.QgsRuleBased3DRenderer.Rule(None)
    for key, expression, wall, roof in rows:
        fill = QgsFillSymbol.createSimple({"color": view3d.plain_colour(roof), "outline_color": view3d.plain_colour(wall), "outline_width": "0.2"})
        root2d.appendChild(QgsRuleBasedRenderer.Rule(fill, 0, 0, expression or "", key))
        for face, colour in ((WALLS, wall), (ROOF, roof)):
            rule = _3d.QgsRuleBased3DRenderer.Rule(_symbol(colour, face, floor_h), expression or "")
            rule.setDescription(key)
            root3d.appendChild(rule)
    layer.setRenderer(QgsRuleBasedRenderer(root2d))
    renderer = _3d.QgsRuleBased3DRenderer(root3d)
    renderer.setLayer(layer)
    layer.setRenderer3D(renderer)
    layer.triggerRepaint()


def show_view(iface) -> None:
    """Brings the 3D view back when the person closed it: closing only hides its panel."""
    window = iface.mainWindow() if hasattr(iface, "mainWindow") else None
    for dock in window.findChildren(QDockWidget) if window is not None else []:
        if VIEW_NAME in dock.windowTitle():
            dock.show()
            dock.raise_()


def open_view(iface, previous=None):
    """Opens (or reuses) a 3D map view and returns its canvas; None when this QGIS cannot do it from a plugin."""
    if iface is None or not hasattr(iface, "createNewMapCanvas3D"):
        return None
    # QGIS does not name the canvas after the view, so the one opened before is recognised by the object itself
    if previous is not None and hasattr(iface, "mapCanvases3D") and any(c == previous for c in iface.mapCanvases3D()):
        show_view(iface)
        return previous
    return iface.createNewMapCanvas3D(VIEW_NAME)


def _lights():
    """A low afternoon sun that casts the shadows, and a weak light from the other side."""
    lights = []
    for direction, intensity, colour in (((0.45, 0.55, -0.70), 0.62, "#fff1d6"), ((-0.60, -0.35, -0.55), 0.18, "#c9dcff")):
        light = _3d.QgsDirectionalLightSettings()
        light.setDirection(QgsVector3D(*direction))
        light.setIntensity(intensity * (1.8 if Qgis.versionInt() >= 40000 else 1.0))   # QGIS 4 renders darker
        light.setColor(QColor(colour))
        lights.append(light)
    return lights


def apply_scene(settings, quality: int, reach_m: float) -> None:
    """Sun, shadows and ambient occlusion on a Qgs3DMapSettings.

    QGIS does not expose the shadow classes to Python, so the settings are written to XML, edited and read back,
    then the view is told what changed (the same path a saved project takes)."""
    level = view3d.QUALITY[quality]
    lights = _lights()
    settings.setLightSources(lights)
    context = QgsReadWriteContext()
    document = QDomDocument()
    element = settings.writeXml(document, context)

    def child(tag):
        node = element.firstChildElement(tag)
        if node.isNull():
            node = document.createElement(tag)
            element.appendChild(node)
        return node

    shadow = child("shadow-rendering")
    shadow.setAttribute("shadow-rendering-enabled", "1" if level["shadows"] else "0")
    shadow.setAttribute("shadow-map-resolution", str(level["shadow_map"]))
    shadow.setAttribute("max-shadow-rendering-distance", str(int(min(6000, max(1500, reach_m * 2)))))
    shadow.setAttribute("shadow-bias", "0.00001")
    shadow.setAttribute("selected-directional-light", "0")                      # QGIS 3: the sun by position
    saved_sun = element.firstChildElement("lights").firstChildElement("directional-light")
    if saved_sun.hasAttribute("id"):                                            # QGIS 4: the sun by id
        shadow.setAttribute("light-source", saved_sun.attribute("id"))
    occlusion = child("screen-space-ambient-occlusion")
    occlusion.setAttribute("enabled", "1" if level["occlusion"] else "0")
    occlusion.setAttribute("intensity", "0.6")
    occlusion.setAttribute("radius", "15")
    occlusion.setAttribute("threshold", "0.5")

    child("axis3d").setAttribute("mode", "Off")      # the axis arrows would be filmed with the buildings

    settings.readXml(element, context)
    settings.resolveReferences(QgsProject.instance())
    settings.setBackgroundColor(QColor("#a9c8e8" if level["shadows"] else "#1c2637"))
    if hasattr(settings, "setMsaaEnabled"):
        settings.setMsaaEnabled(level["smooth"])
    settings.lightSourcesChanged.emit()
    settings.shadowSettingsChanged.emit()
    settings.ambientOcclusionSettingsChanged.emit()
    settings.axisSettingsChanged.emit()


def framing(canvas, layer):
    """The point to look at (3D world coordinates) and the distance that shows the whole layer."""
    extent = layer.extent()
    centre = extent.center()
    point = canvas.mapSettings().mapToWorldCoordinates(QgsVector3D(centre.x(), centre.y(), 0))
    return point, max(150.0, math.hypot(extent.width(), extent.height()) * 0.95)


def build(iface, result, output_path: str, floor_h: float, default_h: float, style_key: str, mark_estimated: bool,
          random_range=None, quality: int = view3d.MEDIUM, previous=None) -> dict:
    if not available():
        raise writer.WriteError(tr("نسخة QGIS هذه لا تحتوي على مكوّن العرض ثلاثي الأبعاد."))
    layer = write_model(result, model_path(output_path), floor_h, default_h, random_range)
    style(layer, style_key, mark_estimated, floor_h, view3d.QUALITY[quality]["textures"])
    project = QgsProject.instance()
    project.addMapLayer(layer)
    changed = None
    if not project.crs().isValid() or project.crs().isGeographic():     # the 3D view needs metres
        project.setCrs(layer.crs())
        changed = layer.crs().authid()
    if iface is not None:
        canvas = iface.mapCanvas()
        target = QgsCoordinateTransform(layer.crs(), canvas.mapSettings().destinationCrs(), project).transformBoundingBox(layer.extent())
        target.scale(1.1)
        canvas.setExtent(target)
        canvas.refresh()
    canvas3d, scene_ok = open_view(iface, previous), True
    if canvas3d is not None:
        try:
            apply_scene(canvas3d.mapSettings(), quality, math.hypot(layer.extent().width(), layer.extent().height()))
        except Exception as exc:  # noqa: BLE001 - the model is already in the project; only the lighting is missing
            scene_ok = False
            QgsMessageLog.logMessage("3D lighting: %s" % exc, "GeoBuildings")
    return {"path": layer.source().split("|")[0], "layer": layer, "crs_changed": changed,
            "opened": canvas3d is not None, "scene_ok": scene_ok, "canvas": canvas3d}
