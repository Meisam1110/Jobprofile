@echo off
REM One-click local launcher for Windows. Creates a Python environment on first run,
REM then starts the app. The app starts EMPTY: create the admin account in the browser.
REM Node.js is only needed if frontend\dist (the built UI) is missing.
setlocal
cd /d "%~dp0"

where py >nul 2>nul && (set PY=py -3) || (set PY=python)

if not exist .venv (
  echo Creating Python virtual environment...
  %PY% -m venv .venv || goto :error
)
call .venv\Scripts\activate.bat

echo Installing backend dependencies...
pip install -q -r backend\requirements.txt || goto :error

if exist frontend\dist\index.html goto :ui_ready
where npm >nul 2>nul || goto :no_node
echo Building the frontend...
pushd frontend
call npm install || (popd & goto :error)
call npm run build || (popd & goto :error)
popd
:ui_ready

netstat -ano | findstr ":8000 " | findstr LISTENING >nul 2>&1
if not errorlevel 1 (
  echo.
  echo Port 8000 is already in use - probably an OLD Job Profile server that would
  echo show old data. Run Clean-Old-Install.bat first, then run this file again.
  pause
  exit /b 1
)

echo.
echo Starting at http://localhost:8000   (first run: create the administrator)   -- Ctrl+C to stop
start "" http://localhost:8000
cd backend
uvicorn app.main:app --port 8000
goto :eof

:no_node
echo.
echo The user interface (frontend\dist) is not built and Node.js was not found.
echo Install Node.js 20+ from https://nodejs.org and run this file again,
echo or use the Windows installer (JobProfile-Windows-Setup), which needs nothing.
pause
exit /b 1

:error
echo.
echo Setup failed - see the message above. Requires Python 3.11+ on PATH.
pause
exit /b 1
