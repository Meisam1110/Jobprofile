@echo off
setlocal EnableExtensions
title Job Profile - remove OLD install and OLD data
echo.
echo  =====================================================
echo    Remove every OLD Job Profile install and its data
echo  =====================================================
echo.
echo  This will:
echo    - stop whatever program is listening on port 8000 (the old server)
echo    - delete the old scheduled task, start-up entry and shortcuts
echo    - delete the old install folders AND their databases:
echo        %LOCALAPPDATA%\JobProfile
echo        %ProgramData%\JobProfile
echo        old backend\jobprofile.db files next to this script
echo.
set /p OK="  Type YES to continue: "
if /i not "%OK%"=="YES" exit /b 0

echo.
echo  Stopping old servers...
schtasks /End /TN "JobProfileServer" >nul 2>&1
schtasks /Delete /TN "JobProfileServer" /F >nul 2>&1
for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":8000 " ^| findstr LISTENING') do (
  echo    stopping process %%p
  taskkill /F /PID %%p >nul 2>&1
)
for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":8000 " ^| findstr LISTENING') do (
  echo    process %%p could not be stopped - run this file as Administrator
)

echo  Removing shortcuts and registry entries...
powershell -NoProfile -ExecutionPolicy Bypass -Command "foreach($d in @([Environment]::GetFolderPath('Desktop'),[Environment]::GetFolderPath('CommonDesktopDirectory'))){Remove-Item -Force -ErrorAction SilentlyContinue (Join-Path $d 'Job Profiles.lnk')}; foreach($d in @([Environment]::GetFolderPath('Programs'),[Environment]::GetFolderPath('CommonPrograms'))){Remove-Item -Recurse -Force -ErrorAction SilentlyContinue (Join-Path $d 'Job Profiles')}; foreach($d in @([Environment]::GetFolderPath('Startup'),[Environment]::GetFolderPath('CommonStartup'))){Remove-Item -Force -ErrorAction SilentlyContinue (Join-Path $d 'Job Profile Server.lnk')}"
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\JobProfile" /f >nul 2>&1
reg delete "HKLM\Software\Microsoft\Windows\CurrentVersion\Uninstall\JobProfile" /f >nul 2>&1
netsh advfirewall firewall delete rule name="Job Profile Server" >nul 2>&1

echo  Deleting old folders and databases...
timeout /t 2 /nobreak >nul
if exist "%LOCALAPPDATA%\JobProfile" rd /s /q "%LOCALAPPDATA%\JobProfile"
if exist "%ProgramData%\JobProfile" rd /s /q "%ProgramData%\JobProfile"
if exist "%~dp0backend\jobprofile.db" del /f /q "%~dp0backend\jobprofile.db"
if exist "%~dp0backend\jobprofile.db-wal" del /f /q "%~dp0backend\jobprofile.db-wal"
if exist "%~dp0backend\jobprofile.db-shm" del /f /q "%~dp0backend\jobprofile.db-shm"

echo.
if exist "%LOCALAPPDATA%\JobProfile" echo  WARNING: %LOCALAPPDATA%\JobProfile still exists - restart the PC and delete it by hand.
if exist "%ProgramData%\JobProfile" echo  WARNING: %ProgramData%\JobProfile still exists - run as Administrator or delete it by hand.
netstat -ano | findstr ":8000 " | findstr LISTENING >nul 2>&1
if not errorlevel 1 (echo  WARNING: something is still listening on port 8000 - restart the PC.) else (echo  Port 8000 is free.)
echo.
echo  Done. Now install the NEW version. Its first page must say
echo  "create the administrator" and the dashboard must be empty.
echo.
pause
