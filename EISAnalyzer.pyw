"""Launcher for EIS Analyzer (double-click on Windows, or: python EISAnalyzer.pyw)."""
import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from eisanalyzer.gui.app import main
    sys.exit(main())
