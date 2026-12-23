@echo off
chcp 65001 >nul
cd /d "%~dp0"
set YGO_HOST=127.0.0.1
set YGO_PORT=8077
set YGO_N_THREADS=16
echo ============================================
echo  YGO DIY Card Studio  http://127.0.0.1:8077
echo  Close this window to stop the server.
echo ============================================
if not exist "ygo-backend.exe" (
  echo [ERROR] ygo-backend.exe not found in this folder.
  pause
  exit /b 1
)
start "" /min powershell -NoProfile -WindowStyle Hidden -Command "Start-Sleep -Seconds 6; Start-Process 'http://127.0.0.1:8077'"
ygo-backend.exe
echo.
echo Server stopped. If this was unexpected, screenshot the messages above.
pause
