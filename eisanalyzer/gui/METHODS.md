## Methods

### 1. Data import and cycle separation
* **.mpr files** (EC-Lab binary) are decoded with *yadg* [1]. For the sample files, the decoded freq, Re(Z), −Im(Z), |Z|, phase, time, cycle number, ⟨Ewe⟩ and ⟨I⟩ were checked: they are **bit-identical** to those from a second, independent decoder (*galvani* [2]).
* **Channels.** *WE* = Ewe/I, *CE* = Ece/I, *Cell* = (Ewe−Ece)/I. For the sample files, Z<sub>cell</sub> = Z<sub>WE</sub> + Z<sub>CE</sub> holds to float32 precision (relative error < 10⁻⁵), which confirms the column assignment.
* **Phase-only data.** When only |Z| and phase are stored (e.g. EIS inside *Modulo Bat*), the tool uses Z = |Z|·exp(j·phase). This convention reproduces the stored Re/Im columns where both exist.
* **Splitting into spectra.** A new spectrum starts wherever any of these happens:
  * the frequency sweep restarts;
  * an EC-Lab counter (`cycle number`, `z cycle`, `Ns`) changes;
  * there is a gap between EIS rows.

  You can also split by a single criterion. Spectra are numbered 1…N, and you can select them either by this number or by the EC-Lab `cycle number`.
* **Files that are not imported or have no impedance data:**
  * **EC-Lab Z Fit result files** (`*_zfit.mpr`, containing a "VMP Cell Characteristics" module) are refused with an explanation. Their Re/−Im columns match the measured frequencies but not the measured values (up to ~80 % different). They are almost perfectly KK-consistent (0.06 % RMS, versus about 10 % for the raw measurement), consistent with a fitted model curve. Four further columns (IDs 128, 129, 130, 161) are undocumented.
  * **Files without EIS** (e.g. CV) are reported as such.
* **Two-electrode check.** A CE channel whose |Z| is below 0.5 % of |Z<sub>WE</sub>| (CE tied to REF) is flagged as noise.
* **Plausibility checks** (shown on the Data and KK pages; they flag what to check, not diagnoses):
  * **Re(Z) < 0.** A passive cell cannot have a negative real impedance, so such points are flagged.
  * **Possible short.** Cell voltage |Ewe| < 10 mV together with |Z| < 5 Ω and phase < 45° at all frequencies is flagged as a possible short circuit.
* **Harmonic analysis.** If EC-Lab recorded it, THD, NSD and NSR (in %) for Ewe and I are shown alongside the KK test. High THD means a non-linear response; high NSR means a noise-dominated measurement.
* **Charge passed** is computed by the trapezoidal integral of ⟨I⟩ over time across the whole file, in mA h.

### 1b. Time-domain data and capacity
* **Voltages:** E<sub>WE</sub> (Ewe), E<sub>CE</sub> (Ece) and E<sub>cell</sub> = Ewe − Ece, as recorded by EC-Lab.
* **Capacity**, in one of three forms:
  * Cumulative ∫ I dt (trapezoidal). It agrees with EC-Lab's (Q − Qo) within the 30 s sampling, for Modulo Bat and CV files.
  * EC-Lab's (Q − Qo). Note that looped GEIS resets it.
  * Per half cycle. This is EC-Lab's "Q charge or discharge" column, which is stored in mA·h (yadg 7.0.1 labels it C). Its values equal ∫ |I| dt restarted at every half cycle (verified in `tests/test_io.py`).
* **Admittance:** Y = 1/Z. Nyquist admittance plots Y″ against Y′. Bode admittance plots |Y| and phase(Y) = −phase(Z). The Black plot shows |Z| against −phase(Z).

### 2. Kramers–Kronig validation (Lin-KK)
* **Model.** The spectrum is fitted with a model that obeys the Kramers–Kronig relations by construction:

  Z<sub>KK</sub> = R₀ + jωL + 1/(jωC) + Σ R<sub>k</sub>/(1 + jωτ<sub>k</sub>)

  The M time constants are fixed and log-spaced between 1/ω<sub>max</sub> and 1/ω<sub>min</sub>, so this is a linear least-squares problem with 1/|Z| weights [10, 11].
* **Choosing M.** M is increased until μ = 1 − Σ|R<sub>k</sub><0| / Σ|R<sub>k</sub>≥0| falls below c = 0.85 [11].
* **Series capacitance.** C is on by default. It is needed for spectra without a low-frequency intercept (blocking or reflective diffusion). Being KK-compliant itself, it cannot hide violations.
* **Outputs:**
  * relative residuals ΔZ′/|Z| and ΔZ″/|Z|;
  * the RMS and maximum residual;
  * the pseudo-χ² (Boukamp [10]);
  * points above a user-set threshold;
  * the largest valid frequency window, which can be applied as a filter with one click.
* **Verification.** Validated against impedance.py's `linKK` for complex, real and imaginary fits, with and without C. M, μ, the fit and the residuals all agree (residuals to 10⁻⁸).
* **Physical checks:**
  * valid synthetic data give residuals at the noise level;
  * a spectrum drifting by 30 % during the sweep is detected.
* **Interpretation.**
  * Valid data give residuals that scatter randomly around zero at about the noise level.
  * Systematic deviations point to drift or non-stationarity (e.g. SOC change during the sweep), non-linearity, or instrumental artefacts.
  * Exclude affected points before fitting or DRT.

### 3. Equivalent-circuit fitting
* **Circuit syntax and element definitions** follow *impedance.py* [3]. Each element impedance is verified against impedance.py to a relative tolerance of 10⁻¹⁰.
* **Objective function.** The fit minimises Σ[(Z′−Z′ₘ)² + (Z″−Z″ₘ)²]/wᵢ². Weighting options:
  * w = |Z| (default)
  * w = 1
  * separate |Z′| and |Z″| weights

  The solver is SciPy's trust-region-reflective least squares with bounds. Parameters whose lower bound is greater than 0 are fitted on a log₁₀ scale.
* **Error metric:**

  **NRMSE = √[(1/N) Σ |Zᵢ − Zₘ,ᵢ|²] / (max|Z| − min|Z|)**

  An alternative denominator, mean |Z|, is available. Different papers normalise NRMSE differently, so the definition used is written into every exported table.
* **Standard errors** come from the linearised covariance s²(JᵀJ)⁻¹. On synthetic data they agree within 35 % with the scatter of 150 Monte-Carlo refits. They are approximate. Parameters that finish on a bound are flagged (**at bound**), and their errors are left undefined.
* **Batch fitting.** Each fit can start from the previous result, which helps with DEIS. If a fit fails, the next one restarts from the initial guesses.

### 4. Smart circuit suggestion
* **Structure hints from the data:**
  * the number of DRT peaks (mGCV), ignoring peaks with less than 5 % of R<sub>pol</sub> and the peak belonging to the low-frequency tail;
  * the angle of the low-frequency Nyquist tail: ≈ 45° means diffusion, > 65° means blocking or reflective behaviour;
  * whether inductive points are present.
* **Candidate circuits.** R₀ (+ L) + n R‖CPE arcs, with n = hint − 1 … hint + 1 (at most 4), combined with each tail option: none, W, Wo, Ws, or a series CPE.
* **Fitting.** Each candidate is fitted from DRT-informed starting values (R<sub>k</sub> = peak area, Q<sub>k</sub> = τ<sub>k</sub><sup>a</sup>/R<sub>k</sub>) plus random restarts. The best six are then refined.
* **Ranking.**
  * BIC = n ln(S/n) + k ln n [13]; AIC is also reported [12].
  * Fits that did not converge, hit a bound, or have a parameter with relative standard error > 100 % are flagged and listed last.
* **Validation.** On synthetic data with 0.5 % noise from four different circuits (1–3 arcs, with W, Wo, Ws and L), the true circuit ranked first in 8 of 8 cases (`tests/test_smart.py`).
* **Limitation.** A statistical ranking cannot prove that a circuit is physically correct: different circuits can be mathematically equivalent or near-indistinguishable. Judge suggestions against your electrochemistry (DRT, SOC dependence, three-electrode data).

### 5. DRT by Tikhonov regularisation
* **Model:**

  Z(f) = R∞ + j2πfL + ∫ γ(ln τ) / (1 + j2πfτ) d ln τ

  γ is expanded in Gaussian radial basis functions centred at τₖ = 1/fₖ. The shape factor is ε = c · 2√ln2 / ⟨Δ ln τ⟩, with c = 0.5 by default. The solution is

  **x = argmin over x ≥ 0 of ‖Ax − b‖² + λ xᵀMx**

  where M is the Gram matrix of the 1st or 2nd derivative of the RBFs. This is the formulation of DRTtools / pyDRTtools [4, 5].
* **Verification against pyDRTtools 0.2** (as a test reference):
  * A, M and the GCV, mGCV and rGCV scores agree within relative 10⁻⁶–10⁻⁸;
  * the final DRT for a given λ agrees within 10⁻⁴ of the peak height, with and without inductance.
* **Verification against an analytical DRT.** For a ZARC element, the recovered DRT matches the analytical one within 3 % of the peak height. R<sub>pol</sub> is within 1 %.
* **Automatic λ selection** (the search covers λ = 10⁻¹⁰ to 10, 8 points per decade, then a local refinement; if λ ends at the edge of this range a warning is shown):
  * modified GCV [8] (default)
  * robust GCV [9]
  * GCV [7]
  * L-curve corner [6]
* **Which rule to use:**
  * *Synthetic benchmark* (`validation/benchmark_lambda_selection.py`: two/three ZARCs, 0.2–1 % noise):
    * plain GCV often under-regularised and produced small spurious peaks;
    * mGCV and rGCV gave the lowest γ error;
    * the L-curve gave the fewest spurious peaks.
  * *Experimental graphite DEIS data (three-electrode cell, CE channel):* the L-curve had two corners of almost equal curvature (λ ≈ 0.01 and ≈ 0.6) and jumped between them from spectrum to spectrum. mGCV/rGCV stayed stable at λ ≈ 0.01–0.02.
  * *Literature:* Maradesa *et al.* [5] also favour GCV/mGCV on their synthetic data.
  * For these reasons **mGCV is the default**.
* **Batch DRT** uses **one common λ by default**: the median of the per-spectrum automatic values. Trends across a DEIS series then reflect the data, not changes in regularisation strength.
* **Always check** that a peak survives a change of λ (e.g. ×0.1 and ×10, via *Manual*) before interpreting it.
* **Outputs.** R<sub>pol</sub> = ∫γ d ln τ is computed exactly from the RBF expansion. A peak's "area_approx" integrates γ between the minima either side of it. It is an estimate only and becomes unreliable for overlapping peaks.
* **Applicability.** DRT assumes data that are causal, linear and stable, i.e. consistent with the Kramers–Kronig relations. Remove or model inductive high-frequency points. A low-frequency diffusion tail that has not been truncated produces a large peak or edge artefact at long τ.

## References
1. P. Kraus, N. Vetsch, C. Battaglia, *yadg: yet another datagram*, J. Open Source Softw. **7** (2022) 4166. doi:10.21105/joss.04166
2. *galvani* – BioLogic .mpr reader, https://github.com/echemdata/galvani (GPL-3.0).
3. M. D. Murbach, B. Gerwe, N. Dawson-Elli, L. Tsui, *impedance.py: A Python package for electrochemical impedance analysis*, J. Open Source Softw. **5** (2020) 2349. doi:10.21105/joss.02349
4. T. H. Wan, M. Saccoccio, C. Chen, F. Ciucci, *Influence of the discretization methods on the distribution of relaxation times deconvolution: implementing radial basis functions with DRTtools*, Electrochim. Acta **184** (2015) 483–499. doi:10.1016/j.electacta.2015.09.097
5. A. Maradesa, B. Py, T. H. Wan, M. B. Effat, F. Ciucci, *Selecting the regularization parameter in the distribution of relaxation times*, J. Electrochem. Soc. **170** (2023) 030502. doi:10.1149/1945-7111/acbca4
6. P. C. Hansen, D. P. O'Leary, *The use of the L-curve in the regularization of discrete ill-posed problems*, SIAM J. Sci. Comput. **14** (1993) 1487–1503. doi:10.1137/0914086
7. G. H. Golub, M. Heath, G. Wahba, *Generalized cross-validation as a method for choosing a good ridge parameter*, Technometrics **21** (1979) 215–223. doi:10.1080/00401706.1979.10489751
8. Y.-J. Kim, C. Gu, *Smoothing spline Gaussian regression: more scalable computation via efficient approximation*, J. R. Stat. Soc. B **66** (2004) 337–356. doi:10.1046/j.1369-7412.2003.05316.x
9. M. A. Lukas, F. R. de Hoog, R. S. Anderssen, *Practical use of robust GCV and modified GCV for spline smoothing*, Comput. Stat. **31** (2016) 269–289.
10. B. A. Boukamp, *A linear Kronig-Kramers transform test for immittance data validation*, J. Electrochem. Soc. **142** (1995) 1885–1894. doi:10.1149/1.2044210
11. M. Schönleber, D. Klotz, E. Ivers-Tiffée, *A method for improving the robustness of linear Kramers-Kronig validity tests*, Electrochim. Acta **131** (2014) 20–27. doi:10.1016/j.electacta.2014.01.034
12. H. Akaike, *A new look at the statistical model identification*, IEEE Trans. Autom. Control **19** (1974) 716–723. doi:10.1109/TAC.1974.1100705
13. G. Schwarz, *Estimating the dimension of a model*, Ann. Stat. **6** (1978) 461–464. doi:10.1214/aos/1176344136
