@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo O ambiente virtual ainda nao existe. Abrindo instalar.bat...
  call instalar.bat
  exit /b %errorlevel%
)
echo Iniciando o Escritorio de Ofertas...
".venv\Scripts\python.exe" -m escritorio.app
if errorlevel 1 (
  echo.
  echo O programa terminou com erro. O log local esta em dados\logs\escritorio.log.
  pause
)
