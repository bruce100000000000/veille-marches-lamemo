@echo off
rem Lance la veille complete : collecte, telechargement, analyse, classement, export Excel.
rem Option : Lancer_veille.cmd --max-pages 3   (essai rapide)
cd /d "%~dp0.."
chcp 65001 >nul
python -m veille veille %*
if errorlevel 1 (
  echo.
  echo La veille s'est arretee sur une erreur. Voir donnees\journaux\
  pause
  exit /b 1
)
start "" "sorties\index.html"
