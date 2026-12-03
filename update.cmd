@echo off
setlocal
cd /d "%~dp0"
if exist ChariAudio.exe (
  ChariAudio.exe --update-tools
  goto finish
)
py -3 -c "import sys; assert sys.version_info >= (3,11)" >nul 2>nul
if not errorlevel 1 (
  py -3 tools.py --update
  goto finish
)
python tools.py --update
:finish
pause
