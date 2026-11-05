"""EIS Analyzer: BioLogic (D)EIS import, equivalent-circuit fitting and Tikhonov DRT."""
from .io import load_file, load_bytes, split_spectra, select_spectra, parse_selection, trim_spectrum
from .circuits import Circuit, PRESETS
from .fitting import fit_circuit, fit_many, nrmse
from .drt import compute_drt

__version__ = "0.2.0"
