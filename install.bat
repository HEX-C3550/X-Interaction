@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
if exist ".venv\Scripts\python.exe" goto packages
where py >nul 2>nul
if errorlevel 1 goto python
py -3.12 -m venv .venv
if not errorlevel 1 goto packages
:python
python -c "import sys; sys.exit(sys.version_info[:2] != (3,12))" || goto failed
python -m venv .venv || goto failed
:packages
".venv\Scripts\python.exe" -m pip install --only-binary=:all: -r requirements.txt || goto failed
".venv\Scripts\python.exe" -m pip check || goto failed
echo Ready. Run start.bat.
exit /b 0
:failed
echo Install failed. Check Python 3.12 x64, network access and folder permissions.
pause
exit /b 1
