@echo off
rem Double-click to start the local preview (see tools/local_preview.py). Keep this window open; close it to stop.
cd /d "%~dp0"
start "" /min cmd /c "timeout /t 2 /nobreak >nul & start http://localhost:8000/"
where python >nul 2>nul
if %errorlevel%==0 (python tools\local_preview.py) else (py tools\local_preview.py)
pause
