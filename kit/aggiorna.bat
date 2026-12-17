@echo off
rem Aggiorna i tassi dei conti deposito (da lanciare a mano o con pianifica.bat)
cd /d "%~dp0"
echo ==== Avvio %date% %time% (utente %USERNAME%, PC %COMPUTERNAME%) >> log.txt
estrazione.exe >> log.txt 2>&1
echo ==== Fine %date% %time% - codice di uscita %ERRORLEVEL% (0 = riuscito) >> log.txt
if exist destinazione.txt call pubblica.bat
