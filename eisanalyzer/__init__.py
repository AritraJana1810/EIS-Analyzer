"""EIS Analyzer: BioLogic (D)EIS import, equivalent-circuit fitting and Tikhonov DRT."""

__version__ = "0.2.4"

# The public functions are loaded on first access (PEP 562), so that starting the
# desktop app does not import pandas/numpy before its splash screen is shown.
_EXPORTS = {
    "load_file": "io", "load_bytes": "io", "split_spectra": "io", "select_spectra": "io",
    "parse_selection": "io", "trim_spectrum": "io",
    "Circuit": "circuits", "PRESETS": "circuits",
    "fit_circuit": "fitting", "fit_many": "fitting", "nrmse": "fitting",
    "compute_drt": "drt",
}
__all__ = list(_EXPORTS) + ["__version__"]


def __getattr__(name):
    mod = _EXPORTS.get(name)
    if mod is None:
        raise AttributeError(f"module 'eisanalyzer' has no attribute {name!r}")
    import importlib
    value = getattr(importlib.import_module(f".{mod}", __name__), name)
    globals()[name] = value
    return value


def __dir__():
    return sorted(__all__)
