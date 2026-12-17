@echo off
rem Da mettere e lanciare nella cartella di rete (es. F:\...) dentro Citrix.
rem Copia qui la pagina aggiornata sul PC locale. Il percorso del PC va in origine.txt (una riga),
rem per esempio: \\Client\C$\Users\TUOUTENTE\Documents\ContiDeposito
chcp 65001 >nul
set "DEST=%~dp0"
if not exist "%DEST%origine.txt" (echo Manca origine.txt & pause & exit /b 1)
set /p ORIG=<"%DEST%origine.txt"
if "%ORIG:~-1%"=="\" set "ORIG=%ORIG:~0,-1%"
if not exist "%ORIG%\data.js" (echo Cartella origine non trovata: %ORIG% & pause & exit /b 1)
for %%F in (index.html data.js exceljs.min.js) do (
  copy /Y "%ORIG%\%%F" "%DEST%%%F" >nul || (echo ERRORE copia %%F & pause & exit /b 1)
)
copy /Y "%DEST%index.html" "%DEST%Confronta_conti.html" >nul
echo %date% %time% copia da %ORIG% OK>> "%DEST%copie.log"
echo Copia completata da %ORIG%
pause
