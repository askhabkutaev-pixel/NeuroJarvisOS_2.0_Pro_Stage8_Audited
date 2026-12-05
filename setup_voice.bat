@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Run setup.bat first.
  exit /b 1
)

.venv\Scripts\python.exe -m pip install -r requirements-voice.txt
if errorlevel 1 exit /b 1
.venv\Scripts\python.exe -m pip install torch --index-url https://download.pytorch.org/whl/cpu
if errorlevel 1 exit /b 1

echo.
echo Voice packages installed. Silero model is downloaded on first TTS use.
echo Check that the selected microphone is available in Windows Sound settings.
exit /b 0
