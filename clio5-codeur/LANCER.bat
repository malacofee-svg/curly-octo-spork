@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  echo Python n est pas installe. Installe-le depuis https://www.python.org/downloads/ en cochant "Add Python to PATH".
  pause
  exit /b
)
py -c "import serial" 2>nul || py -m pip install --quiet -r requirements.txt
py clio5_codeur.py
if errorlevel 1 pause
