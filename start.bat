@echo off
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo Python was not found. Install Python 3.9+ from https://www.python.org and tick "Add Python to PATH".
  pause
  exit /b 1
)
echo Starting Skillage AI Assessment Tracker on http://localhost:8000
start "" http://localhost:8000
python run.py %*
pause
