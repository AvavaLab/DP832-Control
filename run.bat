@echo off
rem Run from source: installs PyQt6 + pyvisa on first start.
cd /d "%~dp0"
py -3 -c "import PyQt6, pyvisa" 2>nul || py -3 -m pip install --user -r requirements.txt
py -3 dp_gui.py %*
if errorlevel 1 pause
