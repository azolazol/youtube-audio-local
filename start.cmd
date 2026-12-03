@echo off
setlocal
cd /d "%~dp0"
if exist ChariAudio.exe (
  ChariAudio.exe
  goto finish
)
py -3 -c "import sys; assert sys.version_info >= (3,11)" >nul 2>nul
if not errorlevel 1 (
  py -3 app.py
  goto finish
)
python -c "import sys; assert sys.version_info >= (3,11)" >nul 2>nul
if not errorlevel 1 (
  python app.py
  goto finish
)
echo Python 3.11 or later is required for the source version.
echo Run install.cmd first, or download the Windows EXE release.
:finish
pause
