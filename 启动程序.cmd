@echo off
setlocal
title Genematic Sitemap Monitor
cd /d "%~dp0"

py -c "import flask, PIL" >nul 2>&1
if errorlevel 1 (
  echo Installing required packages...
  py -m pip install -r requirements.txt
  if errorlevel 1 (
    echo.
    echo Installation failed. Confirm Python is installed, then try again.
    pause
    exit /b 1
  )
)

start "" "http://127.0.0.1:5000"
echo Starting Genematic Sitemap Monitor...
echo Use the browser to click "Crawl and compare".
echo Close this window to stop the server.
py app.py

echo.
echo Server stopped. Press any key to close this window.
pause >nul

endlocal
