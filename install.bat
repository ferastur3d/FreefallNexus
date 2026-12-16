@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
echo ===========================================================
echo   Freefall Nexus 1.2  -  instalacion
echo ===========================================================
rem Python 3.13 o 3.12 (Freefall usa ONNX para la voz local, que aun no soporta 3.14)
set "PY="
py -3.13 -V >nul 2>nul && set "PY=py -3.13"
if not defined PY py -3.12 -V >nul 2>nul && set "PY=py -3.12"
if not defined PY python -c "import sys; exit(0 if (3,12)<=sys.version_info[:2]<(3,14) else 1)" >nul 2>nul && set "PY=python"
if not defined PY (
  echo [!] No se encontro Python 3.13 ni 3.12.
  echo     Instalalo con:  winget install -e --id Python.Python.3.13
  echo     o desde https://www.python.org/downloads/  y vuelve a ejecutar este archivo.
  pause & exit /b 1
)
echo [1/4] Creando entorno virtual .venv con %PY% ...
if not exist .venv\Scripts\python.exe %PY% -m venv .venv || (echo [!] No se pudo crear .venv & pause & exit /b 1)
set "VPY=.venv\Scripts\python.exe"
%VPY% -m pip install --upgrade pip >nul
echo [2/4] Instalando dependencias de Nexus ...
%VPY% -m pip install -r requirements.txt || (echo [!] Fallo instalando requirements.txt & pause & exit /b 1)
echo [3/4] Instalando el motor Freefall (carpeta engine) en el mismo entorno ...
%VPY% -m pip install -e engine || (echo [!] Fallo instalando Freefall & pause & exit /b 1)
echo [4/4] Instalando el control de escritorio de Windows ...
%VPY% -m pip install -r requirements-windows.txt || echo [aviso] El control de escritorio no se instalo; el resto funciona.
%VPY% -m pip check
%VPY% -P -m freefall --version
echo.
echo Listo. Arranca con start.bat  (se abre http://127.0.0.1:8790)
echo Opcional: install_voice.bat para dictado y voz local de Freefall.
pause
