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

# --- smaller bundle = faster first launch (fewer files to read and virus-scan) ---
# babel's ~1,000 locale files are only needed by yadg for parsing numbers in text
# files; .mpr files are binary, and dgbowl-schemas falls back to en_GB when a
# locale is missing.  Qt translations are unused (the interface is English), and
# matplotlib's example data is never loaded.
KEEP_LOCALES = {"root.dat", "en.dat", "en_001.dat", "en_GB.dat", "en_US.dat", "en_150.dat"}


def _keep(dest):
    d = dest.replace("\\", "/")
    if "babel/locale-data/" in d:
        return d.rsplit("/", 1)[-1] in KEEP_LOCALES
    if "PySide6/Qt/translations/" in d or "PySide6/translations/" in d:
        return False
    if "matplotlib/mpl-data/sample_data/" in d:
        return False
    return True


n0 = len(a.datas)
a.datas = [x for x in a.datas if _keep(x[0])]
print(f"EISAnalyzer.spec: removed {n0 - len(a.datas)} unneeded data files")

pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="EIS Analyzer", console=False, icon=icon,
          upx=False, disable_windowed_traceback=False)
coll = COLLECT(exe, a.binaries, a.datas, name="EIS Analyzer", upx=False)
if sys.platform == "darwin":
    app = BUNDLE(coll, name="EIS Analyzer.app", icon=icon, bundle_identifier="org.eisanalyzer.app",
                 info_plist={"NSHighResolutionCapable": True, "CFBundleShortVersionString": "0.2.3",
                             "NSRequiresAquaSystemAppearance": False,
                             "CFBundleDocumentTypes": [{"CFBundleTypeName": "BioLogic EC-Lab data",
                                                        "CFBundleTypeExtensions": ["mpr", "mpt"],
                                                        "CFBundleTypeRole": "Viewer"}]})
