@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    py -m venv .venv
    if errorlevel 1 goto failed
)
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto failed
if not exist ".env" copy .env.example .env >nul
echo.
echo Open http://127.0.0.1:8000 in your browser.
echo Press Ctrl+C here to stop.
echo Edit .env and restart to enable optional Gemini.
".venv\Scripts\python.exe" -m uvicorn reconpilot.server:app --env-file .env --host 127.0.0.1 --port 8000
pause
exit /b
:failed
echo Setup failed. Install Python 3.11 or newer and check your network connection.
pause
exit /b 1
