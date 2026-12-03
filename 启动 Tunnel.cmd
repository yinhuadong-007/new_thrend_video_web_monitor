@echo off
setlocal DisableDelayedExpansion
title Sitemap Template MCP Tunnel
pushd "%~dp0"

if not exist ".env" (
  echo Missing .env. Copy .env.example to .env, then set CONTROL_PLANE_API_KEY.
  pause
  exit /b 1
)

for /f "usebackq tokens=1,* delims==" %%A in (".env") do (
  if /I "%%A"=="CONTROL_PLANE_API_KEY" set "CONTROL_PLANE_API_KEY=%%B"
  if /I "%%A"=="CONTROL_PLANE_TUNNEL_ID" set "CONTROL_PLANE_TUNNEL_ID=%%B"
)

if not defined CONTROL_PLANE_API_KEY (
  echo CONTROL_PLANE_API_KEY is empty. Open .env and paste your runtime key locally.
  pause
  exit /b 1
)

if not defined CONTROL_PLANE_TUNNEL_ID (
  echo CONTROL_PLANE_TUNNEL_ID is empty. Open .env and set the Tunnel ID.
  pause
  exit /b 1
)

set "TUNNEL_CLIENT=%~dp0tunnel-client-runtime-v0.0.19-windows-amd64\tunnel-client-runtime.exe"
if not exist "%TUNNEL_CLIENT%" (
  echo tunnel-client-runtime.exe was not found in the configured local folder.
  echo Expected: %TUNNEL_CLIENT%
  pause
  exit /b 1
)

echo Starting the MCP Tunnel. Keep this window open while using ChatGPT.
"%TUNNEL_CLIENT%" run --control-plane.api-key "env:CONTROL_PLANE_API_KEY" --control-plane.tunnel-id "%CONTROL_PLANE_TUNNEL_ID%" --mcp.command "py -m sitemap_monitor.mcp_server --database %CD%\data\monitor.db" --health.listen-addr "127.0.0.1:0" --health.url-file "%CD%\data\tunnel-health.url"

echo.
echo Tunnel stopped. Press any key to close this window.
pause >nul
popd
endlocal
