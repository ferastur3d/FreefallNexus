@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Ejecuta primero install.bat & pause & exit /b 1)
echo Freefall Nexus en http://127.0.0.1:8790  (cierra esta ventana o Ctrl+C para parar)
.venv\Scripts\python.exe launcher.py %*
