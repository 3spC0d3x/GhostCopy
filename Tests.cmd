@echo off
rem Ejecuta las pruebas automaticas de GhostCopy (sitio de prueba local, sin Internet).
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONUTF8=1
set "PY=python"
where py >nul 2>nul && set "PY=py -3"
%PY% -m unittest discover -s tests -v
pause
endlocal
