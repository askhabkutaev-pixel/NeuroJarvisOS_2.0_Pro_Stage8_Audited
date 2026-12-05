@echo off
setlocal
where docker >nul 2>nul
if errorlevel 1 (
  echo Docker CLI not found. Install Docker Desktop and enable Linux containers.
  exit /b 1
)
docker info >nul 2>nul
if errorlevel 1 (
  echo Docker engine is not available. Start Docker Desktop first.
  exit /b 1
)
docker pull python:3.12-alpine
if errorlevel 1 exit /b 1
docker image inspect python:3.12-alpine >nul 2>nul
if errorlevel 1 exit /b 1
echo Python sandbox image is ready. NeuroJarvis never pulls it automatically.
exit /b 0
