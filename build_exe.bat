@echo off
rem Build a standalone Windows version (no Python needed on the target PC).
rem Result: dist\DP832 Control\DP832 Control.exe and dist\DP832-Control-win64.zip
cd /d "%~dp0"
py -3 -m pip install --upgrade pyinstaller -r requirements.txt
py -3 -m PyInstaller --noconfirm --clean --windowed --name "DP832 Control" --icon dp832.ico --add-data "dp832.ico;." --collect-submodules pyvisa --exclude-module pyvisa.testsuite --exclude-module numpy --exclude-module tkinter dp_gui.py
powershell -NoProfile -Command "Compress-Archive -Force -Path 'dist\DP832 Control' -DestinationPath 'dist\DP832-Control-win64.zip'"
