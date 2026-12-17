@echo off
rem Sans connexion : re-analyse les dossiers deposes dans donnees\dossiers\ et regenere les sorties.
cd /d "%~dp0.."
chcp 65001 >nul
python -m veille analyser %*
start "" "sorties\index.html"
