"""Application entry point."""
from __future__ import annotations

import os
import sys


def main(argv=None):
    os.environ.setdefault("QT_API", "pyside6")
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QFont, QIcon
    from PySide6.QtWidgets import QApplication

    argv = sys.argv if argv is None else argv
    if "--selftest" in argv:
        return selftest([a for a in argv[1:] if not a.startswith("--")])
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName("EIS Analyzer")
    app.setOrganizationName("EISAnalyzer")
    app.setStyle("Fusion")
    from . import theme
    f = QFont(theme.ui_font_family())
    f.setPointSizeF(theme.base_point_size())
    app.setFont(f)
    here = os.path.dirname(os.path.abspath(__file__))
    ic = os.path.join(here, "resources", "app_icon.png")
    if os.path.exists(ic):
        app.setWindowIcon(QIcon(ic))
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("EISAnalyzer.App")
        except Exception:
            pass
    from .main_window import MainWindow
    win = MainWindow()
    win.show()
    files = [a for a in argv[1:] if os.path.isfile(a)]
    if files:
        win.load_paths(files)
    return app.exec()


def selftest(files):
    """Headless end-to-end check, usable on a frozen build:
    EISAnalyzer --selftest file1.mpr [file2.mpr ...]
    Loads each file, splits spectra, fits a circuit, computes a DRT, writes an
    Excel workbook and builds the main window off-screen.  Exit code 0 = OK."""
    import tempfile
    import time
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import numpy as np
    from .. import io as eio
    from ..circuits import Circuit
    from ..drt import compute_drt
    from ..export import write_excel
    from ..fitting import fit_circuit
    ok = True
    log = []
    for f in files:
        try:
            t = time.time()
            try:
                ef = eio.load_file(f)
            except eio.UnsupportedFileError:
                log.append(f"OK  {os.path.basename(f)}: recognised as unsupported (Z Fit result) and refused, as intended")
                continue
            if not ef.available_channels():
                log.append(f"OK  {os.path.basename(f)}: {ef.technique} file without impedance data (nothing to analyse)")
                continue
            ch = ef.available_channels()[0]
            sp = eio.split_spectra(ef, ch)
            s = sp[0]
            c = Circuit("R0-p(R1,CPE1)-p(R2,CPE2)-Wo1")
            g, lo, hi = c.default_guess(s.freq, s.Z)
            r = fit_circuit(c, s.freq, s.Z, g, lo, hi)
            d = compute_drt(s.freq, s.Z, lam="mgcv")
            out = os.path.join(tempfile.gettempdir(), "eisanalyzer_selftest.xlsx")
            import pandas as pd
            write_excel(out, {"spectrum": pd.DataFrame({"f": s.freq, "re": s.Z.real, "im": s.Z.imag})}, {"file": f})
            log.append(f"OK  {os.path.basename(f)}: {ef.technique}, channel {ch}, {len(sp)} spectra, "
                       f"fit NRMSE {100 * r.nrmse:.3f} %, DRT lambda {d.lam:.3g}, R_pol {d.R_pol:.4g} Ohm, "
                       f"{time.time() - t:.1f} s")
            assert np.isfinite(r.nrmse) and np.isfinite(d.R_pol)
        except Exception as e:  # noqa: BLE001
            ok = False
            log.append(f"FAIL {f}: {e!r}")
    # analysis, report and project features (independent of the input files)
    try:
        import numpy as np
        import pandas as pd
        from ..analysis import cycle_summary, dqdv, gitt
        from ..project import load_project, save_project
        from ..report import write_report
        t = np.arange(0, 7200, 10.0)
        cur = np.where(t < 3600, 1.0, -0.9)
        e = np.where(t < 3600, 3.5 + t / 36000, 3.6 - (t - 3600) / 36000)
        dq = np.r_[0.0, 0.5 * (cur[1:] + cur[:-1]) * np.diff(t)] / 3600.0
        ts = pd.DataFrame({"t_s": t, "E_WE_V": e, "I_mA": cur, "Q_int_mAh": np.cumsum(dq), "is_eis": False})
        cs = cycle_summary(ts)
        assert abs(cs["CE (%)"].iloc[0] - 90) < 1
        assert len(dqdv(ts)) > 0
        gitt(ts, 10.0)
        tmp = tempfile.gettempdir()
        from matplotlib.figure import Figure
        fig = Figure()
        fig.subplots().plot([1, 2], [2, 1])
        blocks = [("title", "Self-test"), ("figure", fig, "f"), ("table", cs, "t"), ("refs", ["r"])]
        for ext in ("pdf", "docx"):
            write_report(os.path.join(tmp, f"eisanalyzer_selftest.{ext}"), blocks)
        pp = os.path.join(tmp, "eisanalyzer_selftest.eisproj")
        save_project(pp, {"a.csv": b"1,2,3"}, {"x": 1}, {"cs": cs})
        assert load_project(pp)[1] == {"x": 1}
        log.append("OK  cycle summary, dQ/dV, GITT, PDF + Word report, project file")
    except Exception as e:  # noqa: BLE001
        ok = False
        log.append(f"FAIL analysis/report/project: {e!r}")
    try:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        from .main_window import MainWindow
        w = MainWindow()
        w.show()
        app.processEvents()
        log.append("OK  main window constructed")
        w.close()
    except Exception as e:  # noqa: BLE001
        ok = False
        log.append(f"FAIL GUI: {e!r}")
    log.append("SELFTEST " + ("PASSED" if ok else "FAILED"))
    text = "\n".join(log)
    # windowed executables have no console: always write a log file as well
    logfile = os.path.join(tempfile.gettempdir(), "eisanalyzer_selftest.log")
    with open(logfile, "w", encoding="utf-8") as fh:
        fh.write(text + "\n")
    if sys.stdout is not None:
        try:
            print(text)
            print(f"(log written to {logfile})")
        except Exception:  # noqa: BLE001
            pass
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
