@echo off
setlocal

set "SCRIPT_DIR=%~dp0"
set "PYTHON_EXE=D:\AI\anaconda\envs\pytorch39\python.exe"
if not exist "%PYTHON_EXE%" (
    set "PYTHON_EXE=python"
)

echo ============================================================
echo [gen-repair] Start: generate once, then repair+build
echo [gen-repair] data-dir: "%SCRIPT_DIR%data"
echo [gen-repair] python: "%PYTHON_EXE%"
echo ============================================================

"%PYTHON_EXE%" "%SCRIPT_DIR%generate_once_repair_loop.py" --data-dir "%SCRIPT_DIR%data" %*
set "EXIT_CODE=%ERRORLEVEL%"

if not "%EXIT_CODE%"=="0" (
    echo [gen-repair] Failed with exit code %EXIT_CODE%
) else (
    echo [gen-repair] Success
)

exit /b %EXIT_CODE%
