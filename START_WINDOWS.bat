@echo off
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel% equ 0 (
    py -3 scripts\launch.py %*
) else (
    where python >nul 2>nul
    if errorlevel 1 (
        echo Python 3.10 or newer is required. Install it from https://www.python.org/downloads/windows/
        pause
        exit /b 2
    )
    python scripts\launch.py %*
)
if errorlevel 1 pause
