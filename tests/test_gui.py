"""Off-screen smoke test of the desktop application: load a real file, run
KK, smart suggestion, fit, batch fit and DRT through the GUI, switch themes and
export Excel."""
import os
import sys
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
QtW = pytest.importorskip("PySide6.QtWidgets")
F01 = os.path.join(ROOT, "sample_data", "20261003_Graphite_LCO_DEIS_Post_Formation_LiRef_01_GEIS_C05.mpr")


def _wait(app, timeout=300):
    from PySide6.QtCore import QThreadPool
    t = time.time()
    while QThreadPool.globalInstance().activeThreadCount() > 0 and time.time() - t < timeout:
        app.processEvents()
        time.sleep(0.01)
    for _ in range(20):
        app.processEvents()


@pytest.mark.skipif(not os.path.exists(F01), reason="sample data not present")
def test_gui_end_to_end(tmp_path):
    app = QtW.QApplication.instance() or QtW.QApplication([])
    from PySide6.QtCore import QSettings
    QSettings("EISAnalyzer", "EISAnalyzer").clear()
    from eisanalyzer.export import write_excel
    from eisanalyzer.gui.main_window import MainWindow
    import pandas as pd
    w = MainWindow()
    w.show()
    w.load_paths([F01])
    _wait(app)
    assert len(w.state.spectra_all) == 179
    sb = w.sidebar
    sb.channel.setCurrentIndex(1)
    sb.sw_all.setChecked(False)
    sb.sel_edit.setText("1-179:40")
    sb._apply_sel()
    assert [s.index for s in w.state.selected] == [1, 41, 81, 121, 161]
    sb.fmax.setText("10000")
    sb._filter()
    assert max(s.freq.max() for s in w.state.selected) <= 1e4
    w.kk_page.test_all()
    _wait(app)
    assert len(w.kk_page.batch[w.state.key()][1]) == 5
    w.fit_page.run_smart()
    _wait(app)
    assert w.fit_page.suggestions is not None and len(w.fit_page.suggestions[1].suggestions) > 3
    w.fit_page.use_suggestion(0)
    w.fit_page.fit_current()
    _wait(app)
    assert w.state.fit_single is not None
    w.fit_page.fit_all()
    _wait(app)
    assert len(w.state.fit_batch[w.state.key()]["results"]) == 5
    w.drt_page.compute_all()
    _wait(app)
    assert len(w.state.drt_batch[w.state.key()]["results"]) == 5
    # data page: admittance / Black / channel overlay
    dp = w.data_page
    dp.sw_overlay.setChecked(True)
    for nm in range(dp.nyq_mode.count()):
        for bm in range(dp.bode_mode.count()):
            dp.nyq_mode.setCurrentIndex(nm)
            dp.bode_mode.setCurrentIndex(bm)
            app.processEvents()
            fr = dp._frames("nyq")
            assert len(next(iter(fr.values()))) == 3 * len(w.state.current.freq)  # WE, CE, Cell
    dp.sw_overlay.setChecked(False)
    # cycling page: every plot type exports exactly its columns
    cp = w.cycling_page
    for k in cp.sw_e.values():
        k.setChecked(k.isEnabled())
    for i in range(cp.kind.count()):
        cp.kind.setCurrentIndex(i)
        app.processEvents()
        df = next(iter(cp._frames().values()))
        assert len(df) == 7828
        if cp.kind.currentData() in ("E_t", "EI_t", "E_Q"):
            assert {"E WE (V)", "E CE (V)", "E Cell = Ewe-Ece (V)"} <= set(df.columns)
        if cp.kind.currentData() in ("I_t", "EI_t"):
            assert "I (mA)" in df.columns
    for mode in ("dark", "light", "system"):
        w._apply_appearance(mode)
    for card in (w.data_page.nyq, w.kk_page.trend, w.fit_page.trends, w.fit_page.sug_plot, w.drt_page.overlay):
        frames = card.export_frames()
        assert frames
        fn = tmp_path / "x.xlsx"
        write_excel(str(fn), frames, w.state.info())
        assert len(pd.read_excel(fn, sheet_name=None)) >= 2
    w.close()


F03 = os.path.join(ROOT, "sample_data", "20261003_Graphite_LCO_DEIS_Post_Formation_LiRef_03_GEIS_C05.mpr")


@pytest.mark.skipif(not (os.path.exists(F01) and os.path.exists(F03)), reason="sample data not present")
def test_gui_compare_drt_and_fits_between_files(tmp_path):
    """Two files opened one after the other can be compared: DRT with one common
    lambda (reusing a DRT-tab result when it matches), peak matching, fits of
    every file with the same circuit, project round trip."""
    app = QtW.QApplication.instance() or QtW.QApplication([])
    from PySide6.QtCore import QSettings
    QSettings("EISAnalyzer", "EISAnalyzer").clear()
    import numpy as np
    from eisanalyzer.gui.main_window import MainWindow
    w = MainWindow()
    w.show()
    w.load_paths([F01])
    _wait(app)
    w.load_paths([F03])
    _wait(app)
    cp = w.compare_page
    assert cp.files.count() == 2 and len(cp.chosen()) == 2          # new files are ticked
    w.sidebar.fmax.setText("10000")
    w.sidebar._filter()
    ch = w.state.channel
    cp.channel.setCurrentIndex(cp.channel.findData(ch))
    cp.spec.setText("1,90")
    # a DRT computed in the DRT tab for the active file (F03, spectrum 1) is reused
    w.state.set_current(w.state.selected[0].index)
    w.drt_page.compute_current()
    _wait(app)
    cp.kind.setCurrentIndex(cp.kind.findData("drt"))
    curves = cp._collect()
    reused = [it for lab, c, ls, it in curves if it["drt"] is not None]
    assert len(curves) == 4 and len(reused) == 1 and reused[0]["file"] == os.path.basename(F03)
    cp.compute_drts()
    _wait(app)
    curves = cp._collect()
    lams = {round(it["drt"].lam, 15) for *_, it in curves}
    assert len(lams) == 1                                              # one common lambda for both files
    fr = cp._frames()
    assert set(fr) >= {"DRT", "DRT peaks", "DRT summary"}
    assert set(fr["DRT summary"]["file"]) == {os.path.basename(F01), os.path.basename(F03)}
    cp.kind.setCurrentIndex(cp.kind.findData("drtpk"))
    assert len(cp.plot.fig.axes) == 2
    # circuit fits of both files with the Circuit Fit tab settings
    w.fit_page.circuit_edit.setText("R0-p(R1,CPE1)-p(R2,CPE2)")
    app.processEvents()
    cp.kind.setCurrentIndex(cp.kind.findData("fitpar"))
    cp.fit_compared()
    _wait(app)
    t = cp._frames()["Fit parameters"]
    assert len(t) == 4 and set(t["file"]) == {os.path.basename(F01), os.path.basename(F03)}
    assert np.all(t["NRMSE (%)"] < 10)
    assert len([a for a in cp.plot.fig.axes if a.get_visible()]) == 7 + 1  # 7 free parameters + NRMSE
    # project round trip keeps the comparison fits and DRTs
    p = str(tmp_path / "cmp.eisproj")
    from eisanalyzer.project import load_project, save_project
    save_project(p, w.state.raw, {}, {"compare_drt": cp._drt, "compare_fits": cp._fits})
    _, _, res = load_project(p)
    assert len(res["compare_fits"]) == 4 and len(res["compare_drt"]) == 4
    w.close()


F811 = os.path.join(ROOT, "sample_data", "10_27_26_channel_1_2_PCNMC811_4_6V_DEIS_single_sine_channel_10_C10.mpr")


@pytest.mark.skipif(not os.path.exists(F811), reason="sample data not present")
def test_gui_charge_discharge_selection():
    app = QtW.QApplication.instance() or QtW.QApplication([])
    from PySide6.QtCore import QSettings
    QSettings("EISAnalyzer", "EISAnalyzer").clear()
    from eisanalyzer.gui.main_window import MainWindow
    w = MainWindow()
    w.show()
    w.load_paths([F811])
    _wait(app)
    sb = w.sidebar
    opts = [sb.select_by.itemData(i) for i in range(sb.select_by.count())]
    assert "charge" in opts and "discharge" in opts
    assert sb.sw_all.isChecked()
    sb.select_by.setCurrentIndex(sb.select_by.findData("charge"))   # with "All cycles" on
    app.processEvents()
    assert len(w.state.selected) == 126 and all(s.meta["direction"] == 1 for s in w.state.selected)
    assert sb.list.item(0).text().startswith("#150  chg")
    sb.select_by.setCurrentIndex(sb.select_by.findData("discharge"))
    app.processEvents()
    assert len(w.state.selected) == 149 and sb.list.item(0).text().startswith("#1  dis")
    sb.select_by.setCurrentIndex(sb.select_by.findData("index"))
    app.processEvents()
    assert len(w.state.selected) == 275
    dp = w.data_page
    keys = [dp.color_by.itemData(i) for i in range(dp.color_by.count())]
    assert "direction" in keys and "Q_step_mAh" in keys
    w.close()


@pytest.mark.skipif(not os.path.exists(F811), reason="sample data not present")
def test_gui_charge_then_discharge_batches_are_all_exported(tmp_path, monkeypatch):
    """Fit / DRT / KK on discharge spectra, then on charge spectra: both stay in
    the batch, and File > Export shows and writes both (with a step column)."""
    app = QtW.QApplication.instance() or QtW.QApplication([])
    from PySide6.QtCore import QSettings
    QSettings("EISAnalyzer", "EISAnalyzer").clear()
    import pandas as pd
    from eisanalyzer.gui.export_contents import build_sections
    from eisanalyzer.gui.main_window import MainWindow
    w = MainWindow()
    w.show()
    w.load_paths([F811])
    _wait(app)
    sb = w.sidebar
    sb.sw_all.setChecked(False)
    w.fit_page.circuit_edit.setText("R0-p(R1,CPE1)-p(R2,CPE2)")
    app.processEvents()
    for step in ("discharge", "charge"):
        sb.select_by.setCurrentIndex(sb.select_by.findData(step))
        sb.sel_edit.setText("1-120:50")                       # 3 spectra of this step
        sb._apply_sel(True)
        app.processEvents()
        assert len(w.state.selected) == 3
        w.fit_page.fit_all()
        _wait(app)
        w.drt_page.compute_all()
        _wait(app)
        w.kk_page.test_all()
        _wait(app)
    key = w.state.key()
    assert len(w.state.fit_batch[key]["results"]) == 6
    assert len(w.state.drt_batch[key]["spectra"]) == 6
    assert len(w.kk_page.batch[key][0]) == 6
    assert w.fit_page.batch_info.text().startswith("Batch holds 3 charge (#150, #200, #250) · 3 discharge (#1, #51, #101)")
    sections, warnings = build_sections(w)
    titles = {s["title"]: s["detail"] for s in sections}
    fit_title = next(t for t in titles if t.startswith("Circuit fit, batch"))
    for t in (fit_title, "DRT, batch", "Kramers–Kronig, batch"):
        assert titles[t] == "3 charge (#150, #200, #250) · 3 discharge (#1, #51, #101)"
    assert not any("Circuit fit:" in x or "DRT:" in x or "KK test:" in x for x in warnings)
    # the selection now holds charge spectra only: the export says so
    assert any(x.startswith("Selected spectra: no discharge spectra") for x in warnings)
    # write the workbook through the dialog path, ticking everything
    from eisanalyzer.gui import export_contents
    from PySide6.QtWidgets import QDialog, QFileDialog
    out = str(tmp_path / "export.xlsx")
    monkeypatch.setattr(export_contents.ExportDialog, "exec", lambda self: QDialog.Accepted)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (out, ""))
    w.export_session()
    xl = pd.ExcelFile(out)
    assert xl.sheet_names[:2] == ["Info", "Export contents"]
    contents = pd.read_excel(out, "Export contents")
    # everything ticked by default except GITT (meaningful only for GITT experiments)
    assert set(contents.loc[contents["section"] != "Cycling: GITT", "exported"]) == {"yes"}
    fit = pd.read_excel(out, "Circuit fit (batch)")
    assert list(fit["step"]) == ["discharge"] * 3 + ["charge"] * 3
    assert len(pd.read_excel(out, "DRT batch Summary")) == 6
    assert len(pd.read_excel(out, "KK summary")) == 6
    w.close()
