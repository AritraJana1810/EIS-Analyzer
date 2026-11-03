@echo off
REM ================================================================
REM  Builds the stand-alone Windows application of EIS Analyzer.
REM  Needs Python 3.12 or 3.13 (python.org) ON THE BUILD PC ONLY.
REM  The result runs on any Windows 10/11 PC without Python.
REM ================================================================
setlocal
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)

echo [1/5] Creating clean build environment...
%PY% -m venv .build-venv || goto :error
call .build-venv\Scripts\activate.bat
python -m pip install --upgrade pip >nul
python -m pip install -r requirements-lock.txt pyinstaller || goto :error

echo [2/5] Building application (takes a few minutes)...
rmdir /s /q build dist 2>nul
pyinstaller EISAnalyzer.spec --noconfirm || goto :error

echo [3/5] Self-test of the built program on the sample data...
setlocal enabledelayedexpansion
set FILES=
for %%F in (sample_data\*.mpr) do set FILES=!FILES! "%%~fF"
set FILES=!FILES! "%CD%\examples\synthetic_spectrum.csv"
start "" /wait "dist\EIS Analyzer\EIS Analyzer.exe" --selftest !FILES!
set RC=!errorlevel!
type "%TEMP%\eisanalyzer_selftest.log"
if not "!RC!"=="0" goto :error
endlocal

echo [4/5] Creating portable ZIP...
powershell -NoProfile -Command "Compress-Archive -Force -Path 'dist\EIS Analyzer' -DestinationPath 'dist\EIS-Analyzer-Windows-portable.zip'"

echo [5/5] Creating installer (only if Inno Setup 6 is installed)...
set ISCC="%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if exist %ISCC% (%ISCC% packaging\EISAnalyzer.iss) else (echo     Inno Setup not found - skipped. Get it free at https://jrsoftware.org/isinfo.php)

echo.
echo DONE.  Program:   dist\EIS Analyzer\EIS Analyzer.exe
echo        Portable:  dist\EIS-Analyzer-Windows-portable.zip
echo        Installer: dist\EIS-Analyzer-Setup.exe  (if Inno Setup was found)
pause
exit /b 0
:error
echo.
echo BUILD FAILED - see messages above.
pause
exit /b 1
