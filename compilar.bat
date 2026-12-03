@echo off
cd /d "%~dp0"
if not exist subject_review.py (
  echo ERROR: Falta subject_review.py. Actualizar el repositorio completo con git pull origin main.
  goto error
)
if not exist .venv\Scripts\python.exe py -3 -m venv .venv
if errorlevel 1 goto error
.venv\Scripts\python.exe -m pip install -r requirements.txt pyinstaller
if errorlevel 1 goto error
.venv\Scripts\python.exe -m py_compile app.py core.py subject_review.py catalog_scan.py diagnostic.py advanced.py
if errorlevel 1 goto error
.venv\Scripts\python.exe -c "import subject_review; import catalog_scan; import diagnostic; import advanced; import core; import app; print('Modulos OK')"
if errorlevel 1 goto error
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --windowed --onedir --paths "%CD%" --hidden-import advanced --hidden-import diagnostic --hidden-import catalog_scan --hidden-import subject_review --hidden-import core --name SFI-Autoridades app.py
if errorlevel 1 goto error
echo Ejecutable: dist\SFI-Autoridades\SFI-Autoridades.exe
pause
exit /b 0
:error
pause
exit /b 1
