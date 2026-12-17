@echo off
chcp 65001 >nul
title Fleet Conductor - demo en ligne
cd /d "%~dp0"

echo ============================================================
echo   Fleet Conductor : lancement de la demo en ligne
echo ============================================================
echo.

if not exist "cloudflared-windows-amd64.exe" (
  echo [ERREUR] cloudflared-windows-amd64.exe est introuvable dans ce dossier.
  echo Telechargez-le sur https://github.com/cloudflare/cloudflared/releases/latest
  echo et placez-le a cote de ce fichier.
  pause
  exit /b 1
)

echo 1/3  Demarrage de Neo4j (Docker Desktop doit etre ouvert)...
docker compose up -d
if errorlevel 1 echo      [Attention] Neo4j n'a pas demarre : l'assistant IA ne marchera pas, le reste oui.
echo.

echo 2/3  Demarrage du tableau de bord (nouvelle fenetre, ne pas la fermer)...
start "Fleet Conductor - tableau de bord" cmd /k python dashboard\app.py --auto-jour
timeout /t 15 /nobreak >nul

echo      Le plan de la semaine qui commence aujourd'hui est calcule automatiquement
echo      (environ 8 min la premiere fois de la journee, puis rechargez la page).
echo.
echo 3/3  Ouverture du tunnel (nouvelle fenetre, ne pas la fermer)...
echo      Le lien public https://....trycloudflare.com s'affiche dans la nouvelle fenetre.
start "Fleet Conductor - lien public" cmd /k cloudflared-windows-amd64.exe tunnel --url http://localhost:8050
echo.
echo ============================================================
echo  Copiez le lien https://....trycloudflare.com de la fenetre
echo  "lien public" et envoyez-le. Pour tout arreter : fermez
echo  les deux fenetres.
echo ============================================================
pause
