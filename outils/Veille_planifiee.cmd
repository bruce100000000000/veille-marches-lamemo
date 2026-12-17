@echo off
rem Execution sans fenetre de resultats (utilisee par la tache planifiee).
cd /d "%~dp0.."
chcp 65001 >nul
python -m veille veille >> "donnees\journaux\tache_planifiee.log" 2>&1
