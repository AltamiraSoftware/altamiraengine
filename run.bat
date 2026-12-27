@echo off
setlocal
cd /d "%~dp0"
if not exist .env (
  copy .env.example .env >nul
  echo Se ha creado .env. Rellena tus credenciales y vuelve a ejecutar run.bat.
  start "" notepad .env
  pause
  exit /b 0
)
if not exist .venv\Scripts\python.exe call :venv py -3
if not exist .venv\Scripts\python.exe call :venv python
rem PATH may still be the one from before installing Python.
for /d %%d in ("%LOCALAPPDATA%\Programs\Python\Python3*") do if not exist .venv\Scripts\python.exe call :venv "%%~d\python.exe"
if not exist .venv\Scripts\python.exe (
  echo No se encuentra Python 3.10 o posterior. Instalalo desde python.org.
  pause
  exit /b 1
)
.venv\Scripts\python.exe -c "import tzdata" 2>nul || .venv\Scripts\python.exe -m pip install --disable-pip-version-check -q -r requirements.txt
.venv\Scripts\python.exe app.py
if errorlevel 1 pause
exit /b %errorlevel%

:venv
%* -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul && %* -m venv .venv
exit /b 0
