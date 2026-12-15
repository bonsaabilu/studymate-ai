@echo off
REM ============================================================
REM  StudyMate AI - one-click launcher
REM  Starts the server if it is not already running, then opens
REM  the app in your default browser (http://127.0.0.1:8000).
REM ============================================================
cd /d "%~dp0"

REM Start the server only when nothing is already serving on port 8000.
powershell -NoProfile -Command "try { Invoke-WebRequest 'http://127.0.0.1:8000/api/health' -TimeoutSec 2 -UseBasicParsing | Out-Null } catch { Start-Process -FilePath '.venv\Scripts\python.exe' -ArgumentList 'run.py' -WindowStyle Minimized; Start-Sleep -Seconds 6 }"

start "" "http://127.0.0.1:8000"
