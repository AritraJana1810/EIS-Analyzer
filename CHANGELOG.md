# Changelog

All notable changes to EIS Analyzer. Each section is also shown as the patch
notes of the corresponding release on GitHub.

## Unreleased

### Changed (interface)
- **Run buttons are always visible.** *Fit*, *Compute DRT*, *Test* and the Compare actions sit in a pinned area at the bottom of the settings panel instead of below the settings, where they had to be scrolled to.
- **Tabs show what has been computed** for the active file and channel: e.g. "Circuit Fit ✓ 275" (all fits fine) or "Circuit Fit ⚠ 12" (12 flagged with the report's rules); the same for KK and DRT, and the number of files ticked in Compare. Hover a tab for details.
- **Coloured result tiles:** green when a result passes the checks, amber when it needs a look (parameter at a bound, NRMSE > 2 × batch median, KK residual above threshold, λ at the edge of its range), red when a fit did not converge. The Fit tab's χ² tile is replaced by **At bound** (χ² is in the NRMSE tile's tooltip).
- **Parameter tables:** values are shown in scientific notation when small or large (e.g. `1e-4` instead of a truncated `0.0...`); yes/no columns read "yes"/"no" instead of ✓/✗; parameters at a bound are highlighted in amber.
- **More room for plots:** the sidebar and the settings panel can be hidden (toolbar buttons, *View* menu, Ctrl+[ and Ctrl+]); the choice is remembered. The spectrum number moved from inside the plots to the card titles (and figure file names).
- **Sidebar:** frequency filter and electrode area sit next to the spectrum selection; the file list is only as tall as needed; with *All cycles* on the selection box reads "all spectra"; before a file is opened only a short hint is shown.
- Plots always render at 100 dpi on screen, whatever matplotlib settings a computer has (a system-wide setting could double all plot text).
- Shorter KK tip, with the full explanation on hover.

## v1.0.0 — 2026-12-07

First stable release. It contains everything from v0.1.0–v0.2.4 ([CHANGELOG.md](https://github.com/AritraJana1810/EIS-Analyzer/blob/main/CHANGELOG.md)): BioLogic `.mpr` import, DEIS spectrum separation with charge/discharge detection, Kramers–Kronig validation, equivalent-circuit fitting with smart circuit suggestion, DRT, cycling analysis (dQ/dV, cycle summary, GITT), file comparison, projects, reports, batch processing and Excel export.

### Added
- Author information: created by Aritra Jana, Purdue University. Shown in *Help ▸ About* (with LinkedIn and GitHub links), in the README and as the Windows installer's publisher.
- `CITATION.cff`: GitHub's *Cite this repository* button gives the reference for citing EIS Analyzer in published work.

## v0.2.4 — 2026-11-24

### Fixed
- **Reports no longer freeze the app.** On a file with 275 analysed spectra a PDF report took 72 s with the window frozen. It now takes about 10 s and the window stays responsive (longest pause about 1 s), with a progress window. Figures are copied on the main thread and the file is written in the background.

### Changed
- **Reports are summaries, not per-spectrum tables.** For circuit fit, KK and DRT the report shows the plots, the circuit and settings, the overall fit quality (NRMSE median, 90th percentile and maximum, by charge/discharge) and only the spectra that need attention. Fits are flagged when they did not converge, a parameter ended at a bound, or their NRMSE exceeds 2 × the batch median. Each reason is listed once with the spectra it affects, followed by up to 15 of the worst spectra. Full per-spectrum tables remain in File ▸ Export.
- Long tables in PDF reports are sampled evenly to at most 40 rows; column widths follow their content.
- GITT appears in reports only after the GITT view has been opened, and the Comparison section only when two or more files are compared.

## v0.2.3 — 2026-11-23

### Fixed
- **Batch results are no longer overwritten.** Running *Fit All Selected*, *Compute All Selected* (DRT) or *Test All Selected* (KK) on a second selection of the same file and channel, for example first the discharge spectra and then the charge spectra, used to replace the first batch, so only the last one was exported. Batches now accumulate. A spectrum analysed again replaces only its own earlier result. If the circuit, the analysis settings or the data settings (frequency filter, electrode area, spectrum split) differ, the results would not be comparable: the new batch then replaces the old one and the app says so.
- **File ▸ Export now writes every Cycling result** (plotted curve, dQ/dV, cycle summary, GITT), not only the Cycling view that was on screen. The KK result of the current spectrum is now exported too.

### Added
- **Export contents.** *File ▸ Export* first lists everything that will be written: measured spectra, circuit fit (batch and current spectrum), Kramers–Kronig, DRT and Cycling. For each it shows how many charge, discharge and rest spectra it covers, with spectrum numbers. Each section can be unticked. Warnings name analyses that were not run and gaps such as "Circuit fit: no charge spectra have been fitted". The workbook gets an *Export contents* sheet with the same list.
- **Step column** (charge / discharge / rest) in the batch tables and exported sheets of circuit fit, DRT and KK.
- The Fit, DRT and KK tabs show what their batch holds, e.g. "Batch holds 126 charge (#150–275) · 149 discharge (#1–149)".

### Faster start-up
- Splash screen shown as soon as the app starts.
- scipy is loaded on first use (fit, DRT, dQ/dV) instead of at start-up, and the app no longer loads pandas/numpy before the splash screen. On the same machine, start-up of the program code went from 2.1–2.6 s to 1.3–1.8 s.
- 38 % fewer files in the Windows app (3,103 → 1,910): unused number-format locale data, Qt translations and matplotlib example data were removed. `.mpr` reading is unaffected; on non-English systems the reader falls back to English number formats.

## v0.2.2 — 2026-11-20

### Added
- **Charge and discharge spectra in one file are recognised** (e.g. single-sine DEIS in Modulo Bat). Each spectrum is labelled charge (I > 0), discharge (I < 0) or rest from its mean DC current (EC-Lab convention: I > 0 is oxidation at the working electrode). |⟨I⟩| below 1 % of the file's largest current counts as rest.
- *Select by ▸ Charge spectra / Discharge spectra / Rest spectra* in the sidebar, and "among charge / discharge spectra" in Compare. Numbers then count within that group, e.g. `last` is the last charge spectrum.
- `chg` / `dis` tags in the spectrum list, a *step* column in the spectra table, and *Colour spectra by ▸ Current direction* (charge blue, discharge orange).
- New spectrum variable *Charge since last current reversal* (mA h), for colouring and as the x-axis of fit and DRT trends. On an NMC811 file it agrees with EC-Lab's "Q charge or discharge" within 0.13 %.

### Fixed
- Changing *Select by* while *All cycles* was on did not re-select the spectra.

### Build
- Release files are uploaded directly to a draft release that is published only when all files are present (the Actions artifact storage quota had blocked the first build).

## v0.2.1 — 2026-11-12

### Added
- **Compare DRT spectra and circuit fits between files.**
  - DRTs of all compared files can share one λ (median of the automatic choices), so differences come from the data, not the regularisation. A DRT computed in the DRT tab is reused when it matches.
  - *DRT peaks* view: peaks at similar τ in different files are grouped into numbered processes.
  - *Fit Compared Spectra* fits every compared spectrum with the circuit and settings of the Circuit Fit tab. The *Circuit-fit parameters* view shows each parameter and NRMSE per file, with error bars; parameters at a bound are marked.
  - Fits overlaid on Bode as well as Nyquist plots.
- *Add Files…* button in Compare; newly opened files are ticked automatically. Shared parts of file names are shortened in legends.
- Exports, reports and projects include the comparison DRTs, peaks and fits.

### Build
- macOS app built on the `macos-15` runner (GitHub no longer accepts `macos-14`).

## v0.2.0 — 2026-11-05

### Added
- **Cycling analysis:** dQ/dV (Savitzky–Golay), cycle summary (capacity, coulombic and energy efficiency, retention, voltage hysteresis) and GITT diffusion coefficients (Weppner–Huggins, with √t fit).
- **Electrode-area normalisation** (Ω·cm²) for plots, fits and exports.
- **Compare tab:** overlay several files as Nyquist, Bode, DRT, voltage vs capacity, dQ/dV or cycle summary.
- **DRT peak tracking** across a DEIS series.
- **Projects** (`.eisproj`): save and reopen data, settings and results.
- **Reports** in PDF or Word.
- **Batch processing** of many files into one Excel workbook.
- **Circuit library:** save, import and export your own circuits.

## v0.1.0 — 2026-11-03

First release.
- Reads BioLogic EC-Lab `.mpr` files directly, plus `.mpt` and 3-column text files. Impedance of the working electrode, counter electrode or full cell.
- DEIS: automatic splitting into spectra, selection of one, several or all cycles.
- Equivalent-circuit fitting with your own circuits (R, C, L, CPE, Warburg elements, Gerischer), NRMSE and standard errors for every fit, batch fitting with parameter-trend plots.
- Smart circuit suggestion ranked by BIC.
- Kramers–Kronig validation (Lin-KK).
- Distribution of relaxation times by Tikhonov regularisation, with automatic (GCV, mGCV, rGCV, L-curve) or manual λ.
- EC-Lab-style plots: Nyquist and Bode (impedance and admittance), Black, voltage vs capacity, voltage and current vs time, for each electrode and the full cell.
- Excel export of the data behind every plot; light, dark and system appearance.
- Self-contained Windows installer and macOS app: no Python needed.
