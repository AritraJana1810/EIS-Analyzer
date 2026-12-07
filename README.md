# EIS Analyzer

Created by **Aritra Jana**, Purdue University · [LinkedIn](https://www.linkedin.com/in/aritra-jana-4505301b6/)

A desktop application for BioLogic EC-Lab impedance data. It does five things:

* **Data:** opens `.mpr` files directly (also `.mpt` and 3-column CSV). It splits DEIS, looped GEIS/PEIS and Modulo Bat runs into individual spectra. You can show one cycle, a list (`1,3,7`), a range (`10-20`), every n-th (`1-179:10`) or all cycles, selected by spectrum #, EC-Lab cycle number, half cycle or z cycle. You choose the WE, CE or full-cell channel.
* **Cycling:** for every file, including CV/GCPL runs without EIS. Four views:
  * curves;
  * **dQ/dV** (Savitzky–Golay);
  * **cycle summary**: capacity, coulombic and energy efficiency, retention, hysteresis;
  * **GITT** diffusion coefficients.

  The curves view offers:
  * voltage vs time, current vs time, voltage & current vs time;
  * voltage vs capacity and capacity vs time;
  * for the WE, the CE and the full cell (Ewe − Ece);
  * cycle filter and colouring, and optional specific capacity (mA h g⁻¹).
* **Impedance views:** Nyquist and Bode for impedance *or* admittance, plus Black plots, for the WE, CE or full-cell channel. You can also overlay all three channels for one spectrum.
* **Electrode area:** enter it in the sidebar and everything is shown in Ω·cm², with fit parameters converted (C and Q per cm²).
* **Compare:** open several files (each stays loaded) and overlay them, e.g. cells, temperatures or electrolytes, as Nyquist, Bode, DRT, voltage vs capacity, dQ/dV or cycle summary. DRTs of all files can share one λ, and their peaks are matched into processes across files. All files can be fitted with the same circuit and the fitted parameters compared side by side, with error bars. You can rename each file's legend label.
* **Projects:** File ▸ Save Project stores the data, settings and results in one `.eisproj` file that opens on any computer.
* **Report:** a one-click PDF or Word report with figures, tables, settings and references.
* **Batch processing:** File ▸ Batch Processing runs the KK test, fit, DRT and cycle summary on a whole folder and writes one Excel workbook.
* **Circuit library:** save your own circuits with initial values and bounds, and import or export them to share.
* **KK Test:** a Lin-KK Kramers–Kronig validation of one spectrum or all of them, with residual plots, a residual map, and a one-click filter to the frequency window that passes.
* **Circuit Fit:** fits circuits you type yourself, e.g. `R0-p(R1,CPE1)-p(R2,CPE2)-Wo1`, and shows the **NRMSE for every fit**.
  * **Batch fit** all selected spectra, then show parameter trends against spectrum #, potential, time or charge.
  * **✦ Smart mode** proposes candidate circuits from the DRT and the low-frequency shape, fits them all and ranks them by BIC.
* **DRT:** peak tracking across DEIS series, plus Tikhonov-regularised DRT with automatic λ (mGCV, rGCV, GCV, L-curve) or a manual λ, for one spectrum or a batch (overlay, map, trends).
* **Export:**
  * every plot can be saved as PNG/SVG/PDF/TIFF at 300 dpi, or as an **Excel workbook containing the plotted numbers**;
  * **File ▸ Export** writes every result of the session to one workbook.
* **Appearance:** Light, Dark or Use System Setting (View ▸ Appearance, or the toolbar button).

Equations, validation and references: **Help ▸ Methods** in the app, or `METHODS.md`.

---

## Download
Get the latest version from the **[Releases page](https://github.com/AritraJana1810/EIS-Analyzer/releases)**. Python is **not** needed. What changed in each version: **[CHANGELOG.md](CHANGELOG.md)** (also shown as the patch notes of each release).

| System | File | How to start |
|---|---|---|
| Windows 10/11 | `EIS-Analyzer-Setup.exe` | Run the installer, then start *EIS Analyzer* from the Start menu |
| Windows (no install) | `EIS-Analyzer-Windows-portable.zip` | Unzip and double-click `EIS Analyzer.exe` |
| macOS (Apple silicon) | `EIS-Analyzer-macOS-ARM64.dmg` | Open, drag to Applications |

Then drag a BioLogic `.mpr` file onto the window (or click **Open**).

The program is not code-signed:
* **Windows:** if SmartScreen warns, click **More info → Run anyway**.
* **macOS:** right-click the app and choose **Open** the first time.

## For users: nothing to install
Give users the built application. **Python is not needed.**
* **Windows:** run `EIS-Analyzer-Setup.exe`, or unzip `EIS-Analyzer-Windows-portable.zip` and double-click `EIS Analyzer.exe`.
* **macOS:** open `EIS-Analyzer-macOS-*.dmg` and drag the app to Applications. The app is not code-signed, so on first launch right-click it and choose **Open**.

To check an installation, run the program with `--selftest file.mpr`. The report is written to `%TEMP%\eisanalyzer_selftest.log` on Windows, or `$TMPDIR/eisanalyzer_selftest.log` on macOS.

## For you: building the application (once per release)
PyInstaller builds only for the operating system it runs on, so there are two routes.

**A. On a Windows PC** (needs Python 3.12/3.13 from python.org on that PC only):
double-click `build_windows.bat`. It produces:
* `dist\EIS Analyzer\EIS Analyzer.exe`
* `dist\EIS-Analyzer-Windows-portable.zip`
* `dist\EIS-Analyzer-Setup.exe`, if the free [Inno Setup 6](https://jrsoftware.org/isinfo.php) is installed

The script runs the self-test on the sample data before packaging.

**B. Automatically on GitHub** (no Windows or Mac needed):
1. Add a `## vX.Y.Z — date` section to `CHANGELOG.md` and set the version in `eisanalyzer/__init__.py`, `EISAnalyzer.spec`, `packaging/EISAnalyzer.iss` and `CITATION.cff` (also its `date-released`). Push.
2. Open **Actions ▸ Build apps ▸ Run workflow** and type the version (e.g. `v0.2.3`) in *release*.
3. The Windows installer and zip and the macOS `.dmg` (Apple silicon) appear on the Releases page, with that CHANGELOG section as the patch notes. The release is published only if every build passes.

Leaving *release* empty only builds (files kept as run artifacts for 3 days). The workflow runs the full test suite first and the self-test on every built program; the Windows build also reports its start-up time.

**macOS by hand:** run `./build_macos.sh`.

## For developers
```bash
pip install -r requirements-dev.txt
pytest -v                        # 92 tests
python -m eisanalyzer.gui        # run from source
```
The tests compare the code against independent references:
* galvani (file decoding);
* impedance.py (circuit elements and Lin-KK);
* pyDRTtools (DRT matrices, λ-selection scores and the full DRT);
* analytical ZARC DRTs;
* Monte-Carlo error estimates;
* known-truth circuit recovery (smart mode).

The GUI is tested end-to-end off-screen.

## Author
**Aritra Jana**, Purdue University  
LinkedIn: [linkedin.com/in/aritra-jana-4505301b6](https://www.linkedin.com/in/aritra-jana-4505301b6/)

If you use EIS Analyzer in published work, please cite it: GitHub's **Cite this repository** button (from `CITATION.cff`) gives the reference. Please also cite the methods you used (see `METHODS.md`).

## Licence
Copyright © 2026 Aritra Jana.

EIS Analyzer is free software under the **GNU General Public License v3.0 or later** (see `LICENSE`).
It is required because the bundled `.mpr` reader, [yadg](https://github.com/dgbowl/yadg) (Kraus, Vetsch & Battaglia, *J. Open Source Softw.* **7** (2022) 4166), is GPL-3.0.
Other bundled libraries include:
* Qt / PySide6 (LGPL-3.0)
* NumPy and SciPy (BSD)
* matplotlib (PSF-based)
* pandas (BSD)

Scientific methods and references: see `METHODS.md`.
