@echo off
cd /d "%~dp0"
py -3.12 -m venv .venv || py -3.11 -m venv .venv
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -m pip install -r requirements-build.txt
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -m unittest discover -s tests -v
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --windowed --onedir --name Gold-AI-Bridge --icon assets/gold-ai.ico --collect-all MetaTrader5 --collect-all numpy --hidden-import MetaTrader5._core --exclude-module PySide2 --exclude-module tkinter desktop.py
if errorlevel 1 goto failed
echo Built dist\Gold-AI-Bridge\Gold-AI-Bridge.exe
pause
exit /b
:failed
echo Build failed.
pause
exit /b 1
