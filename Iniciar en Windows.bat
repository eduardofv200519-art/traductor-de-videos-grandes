@echo off
setlocal
title Traductor de videos
cd /d "%~dp0"
if not exist "app.py" (
  echo Primero extrae el ZIP completo: clic derecho, "Extraer todo".
  pause
  exit /b 1
)
set "UV=%~dp0runtime\uv.exe"
set "UV_CACHE_DIR=%~dp0runtime\cache"
set "UV_PYTHON_INSTALL_DIR=%~dp0runtime\python"
set "HF_HOME=%~dp0runtime\modelos"
if not exist "%UV%" (
  echo Preparando el programa por primera vez. Tarda unos minutos...
  if not exist "runtime" mkdir "runtime"
  curl.exe -fL --retry 3 -o "runtime\uv.zip" "https://github.com/astral-sh/uv/releases/download/0.14.0/uv-x86_64-pc-windows-msvc.zip" || goto :fallo
  "%SystemRoot%\System32\tar.exe" -xf "runtime\uv.zip" -C "runtime" || goto :fallo
  del "runtime\uv.zip"
)
set "GPU="
where nvidia-smi >nul 2>nul && set "GPU=--with nvidia-cublas-cu12 --with nvidia-cudnn-cu12==9.*"
echo Abriendo el traductor. No cierres esta ventana negra mientras lo uses.
"%UV%" run --no-project --managed-python --python 3.12 --with-requirements requirements.txt %GPU% app.py "%~1" || goto :fallo
exit /b 0

:fallo
echo.
echo Algo fallo. Revisa tu conexion a internet y vuelve a abrir este archivo.
echo Si sigue igual, copia el texto de esta ventana y pasaselo a Claude.
pause
exit /b 1
