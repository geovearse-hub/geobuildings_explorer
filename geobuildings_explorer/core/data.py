"""Realistic sample data for the preview stage (area: Damanhour). No extraction logic lives here.

All totals add up exactly:  71,284 + 68,917 + 54,306 = 194,507 raw buildings,
63,418 duplicates removed, 131,089 unique buildings (52,330 + 47,016 + 31,743).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List
from .i18n import tr

RAW_BUILDINGS = 194507
DUPLICATES_REMOVED = 63418
UNIQUE_BUILDINGS = 131089
FOOTPRINT_AREA_KM2 = 12.6

MICROSOFT, GOOGLE, OSM, OVERTURE = "microsoft", "google", "osm", "overture"


def fmt_int(value: int) -> str:
    """Western digits with thousands separators, safe inside right-to-left text."""
    return f"{int(value):,}"


class _Localized:
    """Dataclass mixin: the fields named in ``_localized`` are translated when read; the stored texts stay Arabic."""
    _localized = ()

    def __getattribute__(self, name):
        value = object.__getattribute__(self, name)
        if name in object.__getattribute__(self, "_localized"):
            if isinstance(value, str):
                return tr(value)
            if isinstance(value, (list, tuple)):
                return type(value)(tr(v) for v in value)
        return value


@dataclass
class AreaPreset(_Localized):
    _localized = ("name", "region")

    name: str
    region: str
    west: float
    south: float
    east: float
    north: float
    seed: int = 7

    ring = None  # presets are plain rectangles; custom areas carry their own outline

    def to_aoi(self):
        from .aoi import Aoi
        return Aoi.from_bbox(self.west, self.south, self.east, self.north, "preset", self.name)

    @property
    def width_km(self) -> float:
        mid = math.radians((self.south + self.north) / 2)
        return (self.east - self.west) * 111.32 * math.cos(mid)

    @property
    def height_km(self) -> float:
        return (self.north - self.south) * 110.57

    @property
    def area_km2(self) -> float:
        return self.to_aoi().area_km2

    @property
    def perimeter_km(self) -> float:
        return self.to_aoi().perimeter_km

    @property
    def center_text(self) -> str:
        return f"{(self.south + self.north) / 2:.4f}, {(self.west + self.east) / 2:.4f}"


PRESETS: List[AreaPreset] = [
    AreaPreset("مدينة دمنهور", "محافظة البحيرة", 30.43, 31.00, 30.52, 31.07, 7),
    AreaPreset("الإسكندرية، وسط المدينة", "محافظة الإسكندرية", 29.88, 31.17, 29.98, 31.24, 11),
    AreaPreset("التجمع الخامس", "القاهرة الجديدة", 31.40, 29.99, 31.55, 30.06, 19),
    AreaPreset("العاشر من رمضان", "محافظة الشرقية", 31.68, 30.25, 31.80, 30.33, 23),
    AreaPreset("مدينة الأقصر", "محافظة الأقصر", 32.60, 25.66, 32.70, 25.74, 31),
]

AREA_METHODS = [
    # key, title, hint, icon
    ("polygon", "رسم مضلع", "ارسم حدود المنطقة نقطة بعد نقطة", "area"),
    ("rectangle", "رسم مستطيل", "اسحب مستطيلاً فوق لوحة الخريطة", "rectangle"),
    ("extent", "امتداد الخريطة", "استخدم نطاق العرض الحالي للوحة الخريطة", "map"),
    ("layer", "من طبقة", "اختر طبقة مضلعات من مشروع QGIS", "layers"),
    ("coordinates", "إحداثيات يدوية", "اكتب حدود المستطيل بنفسك", "crosshair"),
]


@dataclass
class SourceInfo(_Localized):
    _localized = ("arabic", "description", "origin_label", "license", "coverage", "file_format", "quality_label", "highlights")

    kind: str
    english: str
    arabic: str
    description: str
    origin_label: str
    origin_icon: str
    license: str
    coverage: str
    file_format: str
    count: int
    quality: int
    quality_label: str
    highlights: List[str]
    enabled: bool = True
    in_sample: bool = True      # part of the demo numbers (which add up exactly to the three sources above); real-only sources are False


SOURCES: List[SourceInfo] = [
    SourceInfo(
        MICROSOFT, "Microsoft Global Building Footprints", "بصمات المباني العالمية من مايكروسوفت",
        "مضلعات مبانٍ مستخرجة بنماذج التعلّم العميق من صور الأقمار الصناعية، بتغطية عالمية واسعة وأشكال هندسية منتظمة.",
        "مستخرجة بالذكاء الاصطناعي", "sparkle", "CDLA Permissive 2.0", "عالمية", "GeoJSON / GeoParquet",
        71284, 86, "ممتازة",
        ["تغطية عالمية متجانسة", "هندسة منتظمة للمضلعات", "مناسبة للمدن والمناطق الكبيرة"]),
    SourceInfo(
        GOOGLE, "Google Open Buildings", "المباني المفتوحة من جوجل",
        "مضلعات مبانٍ لكل منها درجة ثقة، بتركيز على الجنوب العالمي بما فيه أفريقيا، وتناسب المناطق التي تقلّ فيها الخرائط التفصيلية.",
        "مستخرجة بالذكاء الاصطناعي", "sparkle", "CC BY 4.0 و ODbL 1.0", "الجنوب العالمي", "CSV مضغوط",
        68917, 82, "جيدة جداً",
        ["درجة ثقة لكل مبنى", "مناسبة للمناطق الريفية والنامية", "تتضمن مساحة كل مبنى"]),
    SourceInfo(
        OSM, "OpenStreetMap", "خريطة الشارع المفتوحة",
        "بيانات مبانٍ يحرّرها مجتمع المتطوعين، وتحمل أوصافاً غنية مثل نوع المبنى وعدد الطوابق عند توفرها.",
        "مساهمات مجتمعية", "users", "ODbL 1.0", "عالمية، والجودة تتفاوت", "OSM XML / PBF",
        54306, 68, "جيدة",
        ["أوصاف غنية: النوع والطوابق", "تحديث مستمر من المتطوعين", "الاكتمال يتفاوت من منطقة لأخرى"]),
    SourceInfo(
        OVERTURE, "Overture Maps Buildings", "مباني Overture Maps",
        "طبقة مبانٍ تجمع OpenStreetMap وEsri Community Maps ومضلعات Microsoft وGoogle في بيانات واحدة منقّاة من التكرار، مع ارتفاع المبنى وعدد طوابقه عند توفرهما.",
        "مدموجة من عدة مصادر", "layers", "ODbL 1.0", "عالمية", "GeoParquet عبر GDAL",
        0, 88, "ممتازة",
        ["مدموجة ومنقّاة من التكرار بين المصادر", "ارتفاع وعدد طوابق عند توفرها", "معرّف ثابت لكل مبنى بين الإصدارات"],
        in_sample=False),
]

# (kind, english, total, progress %, status)
SOURCE_PROGRESS = [
    (MICROSOFT, "Microsoft Global Building Footprints", 71284, 100, "اكتمل"),
    (GOOGLE, "Google Open Buildings", 68917, 82, "قيد التنزيل"),
    (OSM, "OpenStreetMap", 54306, 46, "قيد التنزيل"),
]


@dataclass
class Step:
    title: str
    detail: str
    duration: str
    state: str          # done | running | pending
    weight: float
    progress: float


def make_steps() -> List[Step]:
    extraction = sum(p for _, _, _, p, _ in SOURCE_PROGRESS) / len(SOURCE_PROGRESS) / 100
    return [
        Step("التحقق من حدود المنطقة", "فحص الامتداد ونظام الإحداثيات", "00:00:04", "done", 0.05, 1),
        Step("تجهيز المصادر", "الاتصال بالمصادر وفهرسة البلاطات", "00:00:21", "done", 0.05, 1),
        Step("استخراج بصمات المباني", "تنزيل المضلعات وتصفيتها بحدود المنطقة", "00:04:07", "running", 0.60, extraction),
        Step("الدمج وإزالة التكرار", "مطابقة المباني المتداخلة بين المصادر", "نحو دقيقة", "pending", 0.20, 0),
        Step("حفظ النتائج", "الكتابة في ملف GeoPackage وإضافتها إلى المشروع", "نحو 20 ثانية", "pending", 0.10, 0),
    ]


def overall_progress() -> float:
    return sum(s.weight * s.progress for s in make_steps())


LOG = [
    ("14:02:11", "info", "بدء مهمة جديدة للمنطقة «مدينة دمنهور»."),
    ("14:02:12", "success", "تم التحقق من حدود المنطقة: مساحتها نحو 66.7 كم²."),
    ("14:02:15", "info", "تمت فهرسة 148 بلاطة لتغطية المنطقة."),
    ("14:02:32", "success", "Microsoft Global Building Footprints: اكتمل استخراج 71,284 مبنى."),
    ("14:03:04", "info", "Google Open Buildings: معالجة البلاطة 121 من 148 بحد أدنى للثقة 0.70."),
    ("14:03:41", "warning", "OpenStreetMap: بطء في استجابة الخادم، تمت إعادة المحاولة (2 من 3)."),
    ("14:04:20", "info", "OpenStreetMap: معالجة 24,981 عنصراً من أصل 54,306."),
]

# title, subtitle, count text, status, complete?
RECENT_JOBS = [
    ("مدينة دمنهور", "3 مصادر، بدأت قبل 5 دقائق", "56%", "قيد المعالجة", False),
    ("الإسكندرية، وسط المدينة", "3 مصادر، اكتملت أمس", "402,615 مبنى", "مكتملة", True),
    ("وادي النطرون", "مصدران، اكتملت قبل 3 أيام", "18,742 مبنى", "مكتملة", True),
    ("مدينة الأقصر", "مصدر واحد، أُوقفت يدوياً", "9,118 مبنى", "متوقفة", False),
]

CONTRIBUTION = [(MICROSOFT, "Microsoft", 52330), (GOOGLE, "Google", 47016), (OSM, "OpenStreetMap", 31743)]

SIZE_DISTRIBUTION = [
    ("أقل من 25", 9372), ("25–50", 22845), ("50–100", 41630),
    ("100–200", 35974), ("200–500", 17213), ("أكثر من 500", 4055),
]

# name, buildings, km2, average building m2
ZONES = [
    ("المنطقة المركزية", 28410, 3.6, 78),
    ("الأحياء الشمالية", 24975, 11.2, 92),
    ("الأحياء الجنوبية", 21306, 10.4, 95),
    ("القرى الشرقية", 22880, 17.5, 104),
    ("القرى الغربية", 19640, 15.9, 108),
    ("المنطقة الصناعية", 13878, 8.1, 187),
]

# id, source, area m2, confidence, type, floors, centre
RECORDS = [
    ("MS-00412873", MICROSOFT, 112.4, "—", "غير مصنّف", "—", "31.0412, 30.4731"),
    ("MS-00412874", MICROSOFT, 96.8, "—", "غير مصنّف", "—", "31.0413, 30.4735"),
    ("GO-0118274", GOOGLE, 87.3, "0.91", "غير مصنّف", "—", "31.0398, 30.4702"),
    ("GO-0118275", GOOGLE, 143.9, "0.87", "غير مصنّف", "—", "31.0401, 30.4709"),
    ("OSM-w4417281", OSM, 246.0, "—", "تجاري", "4", "31.0366, 30.4668"),
    ("OSM-w4417302", OSM, 128.5, "—", "سكني", "3", "31.0371, 30.4671"),
    ("GO-0118311", GOOGLE, 54.2, "0.74", "غير مصنّف", "—", "31.0425, 30.4744"),
    ("MS-00413002", MICROSOFT, 318.7, "—", "غير مصنّف", "—", "31.0349, 30.4690"),
    ("OSM-w4417455", OSM, 612.3, "—", "تعليمي", "2", "31.0330, 30.4655"),
    ("MS-00413118", MICROSOFT, 71.6, "—", "غير مصنّف", "—", "31.0380, 30.4725"),
]

# key, name, extension, description, size, icon
EXPORT_FORMATS = [
    ("gpkg", "GeoPackage", ".gpkg", "ملف واحد مفتوح المعيار يدعم عدة طبقات، وهو الأنسب للعمل داخل QGIS.", "41 ميغابايت", "archive"),
    ("shp", "Shapefile", ".shp", "صيغة شائعة تتوافق مع معظم برامج نظم المعلومات الجغرافية.", "52 ميغابايت", "file"),
    ("geojson", "GeoJSON", ".geojson", "نص مفتوح مناسب لتطبيقات الويب وتبادل البيانات.", "97 ميغابايت", "code"),
    ("gdb", "File Geodatabase", ".gdb", "قاعدة بيانات ملفات تفتحها برامج Esri، وتُكتب عبر مشغّل OpenFileGDB في GDAL.", "38 ميغابايت", "database"),
    ("csv", "CSV", ".csv", "جدول بمراكز المباني وخصائصها دون هندسة المضلعات.", "10 ميغابايت", "table"),
]

EXPORT_HISTORY = [
    ("Buildings_Damanhour.gpkg", "131,089 مبنى بصيغة GeoPackage", "قبل ساعتين", "archive"),
    ("Alexandria_Center.geojson", "402,615 مبنى بصيغة GeoJSON", "أمس", "code"),
    ("Wadi_Natrun.shp", "18,742 مبنى بصيغة Shapefile", "قبل 3 أيام", "file"),
]

AVAILABLE_SOURCES = ("osm", "microsoft", "google", "overture")      # sources the extraction can really read
MERGE_STRATEGIES = ["دمج وإزالة التكرار (موصى به)", "إعطاء الأولوية لمصدر واحد", "الاحتفاظ بجميع المصادر دون دمج"]
COORDINATE_SYSTEMS = [
    "WGS 84 (EPSG:4326)",
    "WGS 84 / Pseudo-Mercator (EPSG:3857)",
    "WGS 84 / UTM zone 36N (EPSG:32636)",
    "Egypt 1907 / Red Belt (EPSG:22992)",
]
BATCH_SIZES = ["500 مبنى", "1,000 مبنى", "5,000 مبنى"]


def density(zone) -> int:
    return round(zone[1] / zone[2])
