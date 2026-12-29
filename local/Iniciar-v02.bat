@echo off
cd /d "%~dp0"
if not exist app.py (
  echo Copia estos archivos a la carpeta de Gestion Comercial v0.1.
  pause
  exit /b 1
)
if not exist .venv\Scripts\python.exe (
  py -3 -m venv .venv
  if errorlevel 1 goto error
)
".venv\Scripts\python.exe" -m pip install -r requirements-v02.txt
if errorlevel 1 goto error
".venv\Scripts\python.exe" v02.py
pause
exit /b
:error
echo No se pudo iniciar. Revisa la instalacion de Python.
pause
exit /b 1
