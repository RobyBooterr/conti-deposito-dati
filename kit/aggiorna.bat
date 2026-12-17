@echo off
rem Aggiorna i tassi dei conti deposito.
rem Doppio clic: alla fine mostra l'esito e apre la cartella con data.js gia' selezionato, da copiare in rete.
rem Con il parametro "auto" (attivita' pianificata creata da pianifica.bat) non apre niente.
cd /d "%~dp0"
echo Aggiornamento dei tassi in corso (1-3 minuti)...
echo ==== Avvio %date% %time% (utente %USERNAME%, PC %COMPUTERNAME%) >> log.txt
estrazione.exe >> log.txt 2>&1
set ESITO=%ERRORLEVEL%
echo ==== Fine %date% %time% - codice di uscita %ESITO% (0 = riuscito) >> log.txt
if /i "%~1"=="auto" exit /b %ESITO%
echo.
set ULTIMO=
for /f "usebackq delims=" %%L in (`findstr /b /c:"ESITO:" log.txt`) do set "ULTIMO=%%L"
if defined ULTIMO echo %ULTIMO%
echo.
if "%ESITO%"=="0" (
  echo Fatto. Ora copia data.js nella cartella di rete: si apre la cartella con il file gia' selezionato.
  if exist fonti.js echo Uso le fonti modificate a mano di fonti.js.
  explorer /select,"%~dp0data.js"
) else (
  echo Qualcosa non e' andato a buon fine: si apre log.txt con i dettagli.
  start "" notepad "%~dp0log.txt"
)
pause
