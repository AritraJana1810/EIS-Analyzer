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
