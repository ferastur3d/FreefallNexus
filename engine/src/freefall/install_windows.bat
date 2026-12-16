@echo off
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install_windows.ps1"
if errorlevel 1 (
    echo.
    echo Hubo un error durante la instalacion. Revisa los mensajes anteriores.
    pause
    exit /b 1
)
echo.
pause