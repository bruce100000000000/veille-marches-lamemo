@echo off
rem Saisir ou modifier l'identite de l'entreprise (raison sociale, ICE, IF, RC, e-mail).
rem Les valeurs restent sur ce poste : config\identite_entreprise.yaml (jamais publie).
cd /d "%~dp0.."
chcp 65001 >nul
python -m veille identite
pause
