import os
if os.environ.get("GB_QT", "5") == "6":
    from PyQt6.QtWidgets import *
else:
    from PyQt5.QtWidgets import *
