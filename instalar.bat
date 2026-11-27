@echo off
setlocal
cd /d "%~dp0"
echo.
echo === ESCRITORIO DE OFERTAS - instalacao ===
echo.
where py >nul 2>nul
if errorlevel 1 (
  echo Python 3.12 nao encontrado. Instale Python 3.12 e marque "Add python.exe to PATH".
  pause
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
  echo Criando ambiente virtual...
  py -3.12 -m venv .venv
  if errorlevel 1 (
    echo Nao foi possivel criar o ambiente virtual.
    pause
    exit /b 1
  )
)
echo Instalando dependencias gratuitas...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
  echo Instalacao falhou. Confira a internet e tente novamente.
  pause
  exit /b 1
)
echo.
echo Instalacao concluida. Use iniciar_escritorio.bat.
pause
