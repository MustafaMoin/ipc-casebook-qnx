@echo off
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel% equ 0 (
    py -3 -m ipc_casebook serve --open
) else (
    python -m ipc_casebook serve --open
)
if errorlevel 1 pause
