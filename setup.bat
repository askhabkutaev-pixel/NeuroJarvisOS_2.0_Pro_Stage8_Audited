@echo off
setlocal
cd /d "%~dp0"

where py >nul 2>nul
if errorlevel 1 (
  echo Python Launcher was not found. Install Python 3.12 x64 and enable the py launcher.
  exit /b 1
)

py -3.12 -c "import sys,struct; assert sys.version_info[:2] == (3,12) and struct.calcsize('P') == 8" >nul 2>nul
if errorlevel 1 (
  echo Python 3.12 x64 is required. Install it from python.org, then run setup.bat again.
  exit /b 1
)

if not exist .venv py -3.12 -m venv .venv
if errorlevel 1 exit /b 1

call .venv\Scripts\activate.bat
python -m pip install --upgrade pip setuptools wheel
if errorlevel 1 exit /b 1
python -m pip install -r requirements.txt
if errorlevel 1 exit /b 1
python -m pip install -r requirements-windows.txt
if errorlevel 1 exit /b 1
python -m playwright install chromium
if errorlevel 1 exit /b 1

echo.
echo Core dependencies installed.
echo For Vosk and Silero voice support, run setup_voice.bat.
echo For MediaPipe gestures, run: .venv\Scripts\python.exe -m pip install -r requirements-vision.txt
exit /b 0
