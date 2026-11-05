# PyInstaller build recipe for EIS Analyzer.
#   pip install -r requirements.txt pyinstaller
#   pyinstaller EISAnalyzer.spec --noconfirm
# Output: dist/EIS Analyzer/  (Windows/Linux folder with the executable)
#         dist/EIS Analyzer.app (macOS)
import sys
from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

hidden = (collect_submodules("yadg") + collect_submodules("dgbowl_schemas") + collect_submodules("tzlocal")
          + collect_submodules("pint") + collect_submodules("docx") + ["tzdata", "lxml.etree"]
          + collect_submodules("eisanalyzer") + ["openpyxl", "scipy.optimize", "scipy.signal"])
datas = (collect_data_files("yadg") + collect_data_files("dgbowl_schemas") + collect_data_files("qtawesome")
         + collect_data_files("tzdata") + collect_data_files("pint") + collect_data_files("docx")
         + [("eisanalyzer/gui/resources", "eisanalyzer/gui/resources"),
            ("eisanalyzer/gui/METHODS.md", "eisanalyzer/gui")])
for pkg in ("yadg", "dgbowl_schemas", "xarray", "pandas", "numpy", "scipy", "pydantic", "openpyxl", "pint",
            "tzlocal", "tzdata", "python-docx"):
    try:
        datas += copy_metadata(pkg)
    except Exception:
        pass

excludes = ["pyarrow", "h5py", "h5netcdf", "netCDF4", "zarr", "dask", "numba", "llvmlite", "sympy",
            "jedi", "parso", "PIL.ImageQt", "docutils", "sphinx", "IPython", "PyQt5", "PyQt6", "PySide2", "tkinter", "IPython", "jupyter", "notebook", "pytest", "streamlit",
            "pyDRTtools", "sklearn", "cvxopt", "impedance", "galvani", "PySide6.QtWebEngineCore",
            "PySide6.QtWebEngineWidgets", "PySide6.Qt3DCore", "PySide6.QtQuick", "PySide6.QtQml",
            "PySide6.QtMultimedia", "PySide6.QtPdf", "PySide6.QtCharts", "PySide6.QtDataVisualization"]

icon = "eisanalyzer/gui/resources/app_icon.ico" if sys.platform == "win32" else (
    "eisanalyzer/gui/resources/app_icon.icns" if sys.platform == "darwin" else None)

a = Analysis(["EISAnalyzer.pyw"], pathex=["."], hiddenimports=hidden, datas=datas, excludes=excludes,
             noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="EIS Analyzer", console=False, icon=icon,
          upx=False, disable_windowed_traceback=False)
coll = COLLECT(exe, a.binaries, a.datas, name="EIS Analyzer", upx=False)
if sys.platform == "darwin":
    app = BUNDLE(coll, name="EIS Analyzer.app", icon=icon, bundle_identifier="org.eisanalyzer.app",
                 info_plist={"NSHighResolutionCapable": True, "CFBundleShortVersionString": "0.2.0",
                             "NSRequiresAquaSystemAppearance": False,
                             "CFBundleDocumentTypes": [{"CFBundleTypeName": "BioLogic EC-Lab data",
                                                        "CFBundleTypeExtensions": ["mpr", "mpt"],
                                                        "CFBundleTypeRole": "Viewer"}]})
