@echo off
rem Aggiorna i tassi dei conti deposito.
rem Funziona sia da disco locale sia da cartella di rete (\\server\...): pushd assegna una lettera temporanea.
rem Doppio clic: alla fine mostra l'esito; la pagina Confronta_conti.html nella stessa cartella e' gia' aggiornata.
rem Con il parametro "auto" (attivita' pianificata creata da pianifica.bat) non apre niente.
setlocal
set "AUTO="
if /i "%~1"=="auto" set "AUTO=1"
pushd "%~dp0" 2>nul
if errorlevel 1 (
  echo Non riesco ad aprire la cartella "%~dp0".
  echo Controlla che la cartella di rete sia raggiungibile e che tu abbia i permessi di scrittura.
  if not defined AUTO pause
  exit /b 2
)
if not exist "estrazione.exe" (
  echo In "%~dp0" non trovo estrazione.exe: aggiorna.bat deve stare nella stessa cartella.
  popd
  if not defined AUTO pause
  exit /b 3
)
echo Aggiornamento dei tassi in corso (1-3 minuti)...
(echo ==== Avvio %date% %time% (utente %USERNAME%, PC %COMPUTERNAME%^)) >> log.txt || (
  echo Non posso scrivere in "%~dp0": servono i permessi di scrittura sulla cartella.
  popd
  if not defined AUTO pause
  exit /b 4
)
estrazione.exe >> log.txt 2>&1
set ESITO=%ERRORLEVEL%
echo ==== Fine %date% %time% - codice di uscita %ESITO% (0 = riuscito) >> log.txt
if defined AUTO (
  popd
  exit /b %ESITO%
)
echo.
set ULTIMO=
for /f "usebackq delims=" %%L in (`findstr /b /c:"ESITO:" log.txt`) do set "ULTIMO=%%L"
if defined ULTIMO echo %ULTIMO%
echo.
if "%ESITO%"=="0" (
  echo Fatto. Ricarica Confronta_conti.html per vedere i dati nuovi.
  if exist fonti.js echo Uso le fonti modificate a mano di fonti.js.
) else (
  echo Qualcosa non e' andato a buon fine: si apre log.txt con i dettagli.
  start "" notepad "%CD%\log.txt"
)
popd
pause
exit /b %ESITO%
