@echo off
title GameGuide AI
cd /d "%~dp0"
echo GameGuide starting...
echo Window: http://127.0.0.1:8000/guide
echo Close the app window to stop.
echo.
if defined VIDEO_DEVOUR_FFMPEG goto ffmpeg_ready
rem NOTE: for /d only expands wildcards in the LAST path segment,
rem so walk the WinGet package dirs level by level (nested wildcards never match).
for /d %%P in ("%LOCALAPPDATA%\Microsoft\WinGet\Packages\Gyan.FFmpeg*") do (
  if exist "%%~P\bin\ffmpeg.exe" set "VIDEO_DEVOUR_FFMPEG=%%~P\bin\ffmpeg.exe"
  for /d %%V in ("%%~P\ffmpeg-*") do (
    if exist "%%~V\bin\ffmpeg.exe" set "VIDEO_DEVOUR_FFMPEG=%%~V\bin\ffmpeg.exe"
  )
)
if defined VIDEO_DEVOUR_FFMPEG goto ffmpeg_ready
for /f "delims=" %%F in ('where ffmpeg 2^>nul') do set "VIDEO_DEVOUR_FFMPEG=%%F"
:ffmpeg_ready
if not defined VIDEO_DEVOUR_FFMPEG goto ffmpeg_warn
echo ffmpeg: %VIDEO_DEVOUR_FFMPEG%
for %%P in ("%VIDEO_DEVOUR_FFMPEG%") do set "PATH=%%~dpP;%PATH%"
goto ffmpeg_done
:ffmpeg_warn
echo WARNING: ffmpeg not found. Run: winget install Gyan.FFmpeg
:ffmpeg_done
rem Only use the local proxy when it is actually listening, otherwise every
rem download / model call would fail with "connection refused".
powershell -NoProfile -Command "if (Get-NetTCPConnection -LocalPort 7890 -State Listen -ErrorAction SilentlyContinue) { exit 0 } else { exit 1 }" >nul 2>&1
if errorlevel 1 goto no_proxy
set "HTTPS_PROXY=http://127.0.0.1:7890"
set "HTTP_PROXY=http://127.0.0.1:7890"
set "https_proxy=http://127.0.0.1:7890"
set "http_proxy=http://127.0.0.1:7890"
echo proxy: 127.0.0.1:7890
goto proxy_done
:no_proxy
echo proxy: none (direct connection)
:proxy_done
echo [1/2] Syncing Python deps...
uv sync
if errorlevel 1 goto dep_fail
echo [2/2] Starting backend on port 8000...
for /f "tokens=5" %%P in ('powershell -NoProfile -Command "(Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue).OwningProcess"') do taskkill /PID %%P /F >nul 2>&1
start "" /b powershell -NoProfile -WindowStyle Hidden -Command "Start-Sleep -Seconds 8; Start-Process 'http://127.0.0.1:8000/guide'"
echo The browser will open automatically in about 8 seconds.
echo Keep THIS window open while using. Closing it stops the service.
echo.
uv run python backend\api\main.py
echo.
echo Server stopped. You can close this window.
pause
exit /b 0
:dep_fail
echo ERROR: dependency sync failed. Check network and retry.
pause
exit /b 1
