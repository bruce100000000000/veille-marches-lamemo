@echo off
rem Installation sur un nouveau poste : verifie Python, installe les bibliotheques, propose la tache quotidienne.
cd /d "%~dp0"
chcp 65001 >nul
where python >nul 2>nul
if errorlevel 1 (
  echo Python est introuvable. Installez Python 3.11 ou plus recent depuis https://www.python.org/downloads/
  echo en cochant "Add python.exe to PATH", puis relancez Installer.cmd
  pause
  exit /b 1
)
python -m pip install -r requirements.txt
if errorlevel 1 (
  echo Echec de l'installation des bibliotheques.
  pause
  exit /b 1
)
if not exist "donnees\journaux" mkdir "donnees\journaux"
python tests\test_extraction.py
echo.
echo Identite de l'entreprise (restera sur ce poste uniquement) :
python -m veille identite
echo.
choice /M "Planifier la veille chaque jour a 07:30 sur ce poste"
if errorlevel 2 goto fin
call Planifier_tache_quotidienne.cmd
:fin
echo.
echo Installation terminee. Lancez Lancer_veille.cmd pour une premiere veille.
pause
