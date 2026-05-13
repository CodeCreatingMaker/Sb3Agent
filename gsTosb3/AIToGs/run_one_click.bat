@echo off
setlocal

set "SCRIPT_DIR=%~dp0"
set "PYTHON_EXE=D:\AI\anaconda\envs\pytorch39\python.exe"
if not exist "%PYTHON_EXE%" (
    set "PYTHON_EXE=python"
)

echo ============================================================
echo [one-click] Start batch generate+auto-repair+build
echo [one-click] data-dir: "%SCRIPT_DIR%data"
echo [one-click] python: "%PYTHON_EXE%"
echo ============================================================

"%PYTHON_EXE%" "%SCRIPT_DIR%auto_repair_build.py" --data-dir "%SCRIPT_DIR%data" %*
set "EXIT_CODE=%ERRORLEVEL%"

if not "%EXIT_CODE%"=="0" (
    echo [one-click] Failed with exit code %EXIT_CODE%
) else (
    echo [one-click] Success
)

exit /b %EXIT_CODE%
