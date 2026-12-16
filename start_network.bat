@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Ejecuta primero install.bat & pause & exit /b 1)
echo Modo red local: activa antes el modo equipo en Sistema ^> Equipo (si no, solo responde a este PC).
echo Si otros equipos no conectan, ejecuta open_firewall.bat como administrador.
.venv\Scripts\python.exe launcher.py --network --no-browser %*
