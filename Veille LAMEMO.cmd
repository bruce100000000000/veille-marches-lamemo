@echo off
rem Ouvre l'application Veille LAMEMO dans le navigateur.
cd /d "%~dp0"
chcp 65001 >nul
where python >nul 2>nul
if errorlevel 1 (
  echo Python est introuvable sur cet ordinateur. Lancez d'abord Installer.cmd
  pause
  exit /b 1
)
python -c "import requests, bs4, openpyxl, yaml, pymupdf, docx" >nul 2>nul
if errorlevel 1 (
  echo Les bibliotheques ne sont pas installees. Lancez d'abord Installer.cmd
  pause
  exit /b 1
)
title Veille LAMEMO - laissez cette fenetre ouverte
python -m veille interface
if errorlevel 1 pause
