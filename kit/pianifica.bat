@echo off
rem Crea l'attivita pianificata: ogni giorno alle 7:00 lancia aggiorna.bat
schtasks /Create /TN "Conti deposito - aggiornamento tassi" /TR "\"%~dp0aggiorna.bat\"" /SC DAILY /ST 07:00 /F
echo Fatto. Per toglierla: schtasks /Delete /TN "Conti deposito - aggiornamento tassi" /F
pause
