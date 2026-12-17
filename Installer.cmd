@echo off
rem Installation sur un nouveau poste : verifie Python, installe les bibliotheques,
rem cree le raccourci « Veille LAMEMO » sur le bureau, puis ouvre l'application.
cd /d "%~dp0"
chcp 65001 >nul
where python >nul 2>nul
if errorlevel 1 (
  echo Python est introuvable. Installez Python 3.11 ou plus recent depuis https://www.python.org/downloads/
  echo en cochant "Add python.exe to PATH", puis relancez Installer.cmd
  pause
  exit /b 1
)
echo Installation des bibliotheques...
python -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 (
  echo Echec de l'installation des bibliotheques. Verifiez la connexion Internet et relancez Installer.cmd
  pause
  exit /b 1
)
if not exist "donnees\journaux" mkdir "donnees\journaux"
python tests\test_extraction.py >nul
if errorlevel 1 (
  echo Attention : les tests internes ont echoue. Lancez "python tests\test_extraction.py" pour le detail.
)
echo Creation du raccourci « Veille LAMEMO » sur le bureau...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\Veille LAMEMO.lnk'); $s.TargetPath='%~dp0Veille LAMEMO.cmd'; $s.WorkingDirectory='%~dp0'; $s.WindowStyle=7; $s.IconLocation='%SystemRoot%\System32\shell32.dll,22'; $s.Description='Veille des marches publics LAMEMO'; $s.Save()"
echo.
echo Installation terminee. L'application va s'ouvrir dans votre navigateur.
echo Premier usage : onglet Reglages (identite, compte du portail, veille automatique).
echo Ensuite, ouvrez-la avec le raccourci « Veille LAMEMO » du bureau.
echo.
start "Veille LAMEMO" /min "%~dp0Veille LAMEMO.cmd"
timeout /t 5 >nul
