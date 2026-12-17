@echo off
rem Da mettere e lanciare nella cartella di rete (es. F:\...) dentro Citrix.
rem Copia qui la pagina aggiornata sul PC locale. Il percorso del PC va in origine.txt (una riga),
rem per esempio: \\Client\C$\Users\TUOUTENTE\Documents\ContiDeposito
rem Ogni esecuzione scrive in copie.log (stessa cartella) cosa ha copiato o l'errore.
chcp 65001 >nul
setlocal EnableDelayedExpansion
set "DEST=%~dp0"
set "LOG=%DEST%copie.log"
set "ERR=0"
echo.>> "%LOG%"
echo [%date% %time%] Avvio copia - utente %USERNAME% su %COMPUTERNAME%>> "%LOG%"
if not exist "%DEST%origine.txt" (
  echo [%date% %time%] ERRORE: manca origine.txt in %DEST%>> "%LOG%"
  echo ERRORE: manca origine.txt & pause & exit /b 1
)
set /p ORIG=<"%DEST%origine.txt"
if "!ORIG:~-1!"=="\" set "ORIG=!ORIG:~0,-1!"
echo [%date% %time%] Origine: !ORIG!>> "%LOG%"
echo [%date% %time%] Destinazione: %DEST%>> "%LOG%"
if not exist "!ORIG!\data.js" (
  echo [%date% %time%] ERRORE: cartella origine non raggiungibile o senza data.js: !ORIG!>> "%LOG%"
  echo ERRORE: cartella origine non trovata: !ORIG! & pause & exit /b 1
)
for %%F in (index.html data.js exceljs.min.js) do (
  copy /Y "!ORIG!\%%F" "%DEST%%%F" >nul
  if errorlevel 1 (
    set "ERR=1"
    echo [!date! !time!] ERRORE copia %%F>> "%LOG%"
  ) else (
    for %%A in ("%DEST%%%F") do echo [!date! !time!] Copiato %%F - %%~zA byte, file del %%~tA>> "%LOG%"
  )
)
copy /Y "%DEST%index.html" "%DEST%Confronta_conti.html" >nul
if errorlevel 1 (set "ERR=1" & echo [%date% %time%] ERRORE creazione Confronta_conti.html>> "%LOG%") else (echo [%date% %time%] Aggiornato Confronta_conti.html>> "%LOG%")
if "!ERR!"=="0" (
  echo [%date% %time%] FINE: copia OK>> "%LOG%"
  echo Copia completata da !ORIG!. Dettagli in copie.log
) else (
  echo [%date% %time%] FINE: copia CON ERRORI>> "%LOG%"
  echo Copia con ERRORI: guarda copie.log
)
pause
exit /b !ERR!
