import os

# pyDRTtools (used only as an independent reference in tests) imports its Qt GUI
# on package import; make that work headless.
os.environ["QT_API"] = "pyside6"  # keep qtawesome/matplotlib on PySide6 even though pyDRTtools loads PyQt5
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MPLBACKEND", "Agg")
try:  # bind qtpy/qtawesome to PySide6 before pyDRTtools pulls in PyQt5
    import PySide6.QtWidgets  # noqa: F401
    import qtpy  # noqa: F401
    import qtawesome  # noqa: F401
except ImportError:
    pass
try:
    import matplotlib
    matplotlib.use("Agg", force=True)
    _orig = matplotlib.use
    matplotlib.use = lambda *a, **k: None  # pyDRTtools.GUI forces Qt5Agg
    try:
        import pyDRTtools.runs  # noqa: F401
    except Exception:
        pass
    matplotlib.use = _orig
except ImportError:
    pass
