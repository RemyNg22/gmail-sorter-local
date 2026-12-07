@echo off
REM Usage : reauth.bat perso pro   (les identifiants de config\accounts.yaml)
cd /d "%~dp0"

if "%~1"=="" (
    echo Usage : reauth.bat IDENTIFIANT [IDENTIFIANT ...]
    echo Exemple : reauth.bat perso pro
    pause
    exit /b 1
)

for %%A in (%*) do (
    echo.
    echo === Compte %%A : connecte-toi avec CE compte dans le navigateur ===
    docker compose run --rm -p 127.0.0.1:8080:8080 gmail-agent python main.py auth %%A
)

echo.
echo Termine. Prochaine re-autorisation a faire dans 6 jours maximum.
echo L'agent (serve) n'a pas besoin d'etre arrete : il prend le nouveau jeton tout seul.
pause
