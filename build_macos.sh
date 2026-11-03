#!/usr/bin/env bash
# Builds the stand-alone macOS application (EIS Analyzer.app) and a .dmg.
# Needs Python 3.12/3.13 on the BUILD Mac only; the .app runs without Python.
# Build on Apple-silicon for Apple-silicon Macs, on Intel for Intel Macs.
set -euo pipefail
cd "$(dirname "$0")"
PY=${PYTHON:-python3}
echo "[1/4] Creating clean build environment..."
$PY -m venv .build-venv
source .build-venv/bin/activate
python -m pip install --upgrade pip >/dev/null
python -m pip install -r requirements-lock.txt pyinstaller
echo "[2/4] Building application..."
rm -rf build dist
pyinstaller EISAnalyzer.spec --noconfirm
echo "[3/4] Self-test of the built program..."
"dist/EIS Analyzer.app/Contents/MacOS/EIS Analyzer" --selftest examples/synthetic_spectrum.csv $(ls sample_data/*.mpr 2>/dev/null)
echo "[4/4] Creating disk image..."
hdiutil create -volname "EIS Analyzer" -srcfolder "dist/EIS Analyzer.app" -ov -format UDZO "dist/EIS-Analyzer-macOS.dmg"
echo "DONE: dist/EIS Analyzer.app and dist/EIS-Analyzer-macOS.dmg"
echo "Note: the app is not code-signed; on first launch right-click it and choose Open."
