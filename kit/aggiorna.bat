@echo off
rem Aggiorna i tassi dei conti deposito (da lanciare a mano o con pianifica.bat)
cd /d "%~dp0"
echo ==== %date% %time% >> log.txt
estrazione.exe >> log.txt 2>&1
