@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem Microfono y reconocimiento de voz local de Freefall (unos 120 MB). Requiere Python 3.12 o 3.13.
.venv\Scripts\python.exe -m pip install -e "engine[voice,local-stt]" || (echo [!] Fallo & pause & exit /b 1)
.venv\Scripts\python.exe -P -m freefall speech-model install parakeet:v3
pause
