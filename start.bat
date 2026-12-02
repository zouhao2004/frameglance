@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title FrameGlance - Portable Local Server
set PYTHONUTF8=1
set PYTHONDONTWRITEBYTECODE=1

if not exist "runtime\python.exe" goto missing
if not exist "app.py" goto missing

echo FrameGlance is starting...
echo No Python installation or dependency setup is required.
"runtime\python.exe" app.py %*
if errorlevel 1 goto failed
goto end

:missing
echo.
echo The portable runtime is incomplete. Please extract the entire ZIP again.
goto failed

:failed
echo.
echo FrameGlance stopped unexpectedly. Review the message above for details.
pause

:end
endlocal
