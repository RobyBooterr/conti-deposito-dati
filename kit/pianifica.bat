@echo off
rem Crea l'attivita pianificata: ogni giorno alle 7:00 lancia aggiorna.bat.
rem Se a quell'ora il PC e' spento, parte appena lo accendi (opzione "esegui appena possibile").
schtasks /Create /TN "Conti deposito - aggiornamento tassi" /TR "\"%~dp0aggiorna.bat\" auto" /SC DAILY /ST 07:00 /F
powershell -NoProfile -Command "$s=New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries; Set-ScheduledTask -TaskName 'Conti deposito - aggiornamento tassi' -Settings $s | Out-Null; 'Recupero dei giri persi: attivo'"
echo Fatto. Per toglierla: schtasks /Delete /TN "Conti deposito - aggiornamento tassi" /F
pause
