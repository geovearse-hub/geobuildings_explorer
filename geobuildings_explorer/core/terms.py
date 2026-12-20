"""Fixed texts used across the interface (single place to edit wording).

Texts are read as attributes (``terms.JOB_DONE``) and translated when read, so a language change applies at once.
"""
from .i18n import tr

VERSION = "0.7.0"
APP_NAME = "GeoBuildings Explorer"
DEVELOPER_NAME = "Khaled El Serafy"
DEVELOPER_URL = "https://www.linkedin.com/in/khaled-elserafy-4317b22a4/"

_TEXTS = {
    'APP_TAGLINE': "مستكشف المباني الجغرافي",
    'PREVIEW_MODE': "وضع المعاينة",
    'PREVIEW_HINT': "الأرقام والخرائط المعروضة بيانات تجريبية، ولا يُنفَّذ أي استخراج فعلي في هذه المرحلة.",
    'NOT_YET_AVAILABLE': "هذه الميزة قيد التطوير وستتوفر في المرحلة التالية.",
    'PREVIEW_NO_EXTRACTION': "وضع المعاينة: هذه الواجهة لا تنفّذ استخراجاً فعلياً بعد.",
    'PREVIEW_STOPPED': "تم إيقاف العملية في وضع المعاينة.",
    'DRAWING_TOOL_SOON': "أداة الرسم على لوحة الخريطة ستتوفر في المرحلة التالية.",
    'MAP_TOOL_NEEDS_QGIS': "أدوات الخريطة تعمل داخل QGIS فقط.",
    'AOI_SET': "تم تحديد المنطقة.",
    'AOI_CANCELLED': "أُلغي تحديد المنطقة.",
    'AOI_CLEARED': "أُزيل التحديد المخصص وعادت المنطقة الجاهزة.",
    'AOI_TOO_LARGE': "المنطقة كبيرة جداً وقد يستغرق الاستخراج وقتاً طويلاً، فكّر في تصغيرها.",
    'NO_POLYGON_LAYERS': "لا توجد طبقات مضلعات في المشروع الحالي.",
    'LAYER_EMPTY': "الطبقة المختارة لا تحتوي على مضلعات صالحة.",
    'COORDS_INVALID': "تحقّق من الأرقام: يجب أن يكون الغرب أقل من الشرق والجنوب أقل من الشمال.",
    'PICK_POLYGON_HINT': "انقر لإضافة نقاط المضلع، وبزر الفأرة الأيمن أو بنقرتين تنهي الرسم. Backspace يحذف آخر نقطة، وEsc يلغي.",
    'PICK_RECTANGLE_HINT': "اسحب على الخريطة لرسم مستطيل. Esc يلغي.",
    'LINK_FAILED': "تعذّر فتح الرابط، حاول مرة أخرى.",
    'SETTINGS_RESET': "أُعيدت الإعدادات إلى قيمها الافتراضية.",
    'STATUS_RUNNING': "قيد المعالجة",
    'STATUS_STOPPED': "متوقفة",
    'NEEDS_OSM': "فعّل مصدراً واحداً على الأقل من صفحة «مصادر بيانات المباني».",
    'ALREADY_RUNNING': "هناك عملية استخراج قيد التنفيذ بالفعل.",
    'STOPPING': "جارٍ إيقاف العملية...",
    'JOB_DONE': "اكتمل الاستخراج: %s مبنى.",
    'JOB_PARTIAL': "اكتمل الاستخراج: %s مبنى، لكن تعذّر مصدر %s؛ التفاصيل في «سجل العمليات».",
    'JOB_EMPTY': "اكتمل الاستخراج دون العثور على مبانٍ ضمن المعايير الحالية.",
    'JOB_STOPPED': "أُوقفت العملية.",
    'JOB_FAILED': "فشل الاستخراج. راجع سجل العمليات.",
    'NO_RESULTS': "لا توجد نتائج بعد. ابدأ الاستخراج أولاً.",
    'EXPORT_DONE': "تم التصدير: %s",
    'CONNECTED': "متصل بـ QGIS",
    'CONNECTED_HINT': "الاستخراج الفعلي متاح من أربعة مصادر: OpenStreetMap وMicrosoft وGoogle وOverture.",
    'EXPORT_NEEDS_QGIS': "وضع المعاينة: التصدير يعمل داخل QGIS فقط.",
    'PATH_REQUIRED': "اكتب مسار ملف الإخراج أو اختره بزر «استعراض».",
}


def __getattr__(name):
    if name == "VERSION_TEXT":
        return tr("الإصدار %s") % VERSION
    if name in _TEXTS:
        return tr(_TEXTS[name])
    raise AttributeError("module %r has no attribute %r" % (__name__, name))
