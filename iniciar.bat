@echo off
cd /d "%~dp0"
if not exist subject_review.py (
  echo ERROR: Falta subject_review.py. Actualizar el repositorio completo con git pull origin main.
  goto error
)
if not exist .venv\Scripts\python.exe py -3 -m venv .venv
if errorlevel 1 goto error
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto error
.venv\Scripts\python.exe -c "import subject_review; import catalog_scan; import diagnostic; import advanced; import core; print('Modulos OK')"
if errorlevel 1 goto error
.venv\Scripts\python.exe app.py
if errorlevel 1 goto error
exit /b 0
:error
pause
exit /b 1
