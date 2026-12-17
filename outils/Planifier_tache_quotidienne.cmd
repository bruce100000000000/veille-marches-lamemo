@echo off
rem Cree une tache Windows qui lance la veille chaque jour a 09:00 (modifiable ci-dessous ou dans l application, onglet Reglages).
rem A executer une fois, par vous. Pour la supprimer : schtasks /Delete /TN "Veille marches LAMEMO" /F
cd /d "%~dp0.."
set HEURE=09:00
schtasks /Create /TN "Veille marches LAMEMO" /SC DAILY /ST %HEURE% /F /TR "\"%~dp0Veille_planifiee.cmd\""
echo.
echo Tache planifiee chaque jour a %HEURE%. Les resultats seront dans le dossier sorties\
pause
