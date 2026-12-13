@echo off
rem GhostCopy - copiador de webs offline. Doble clic para abrir la interfaz.
rem Tambien sirve por linea de comandos:  GhostCopy.cmd https://ejemplo.com -d 2
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
title GHOST//COPY
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (
  echo No se ha encontrado Python 3. Instalalo desde https://www.python.org/downloads/ ^(marca "Add to PATH"^).
  pause
  exit /b 1
)
%PY% -m ghostcopy %*
if errorlevel 1 pause
endlocal
