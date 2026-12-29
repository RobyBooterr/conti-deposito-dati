@echo off
rem Crea l'attivita pianificata: ogni giorno alle 8:45 lancia aggiorna.bat.
rem Se l'attivita esiste gia (anche con un altro orario) viene sostituita: non se ne crea una seconda.
rem Se a quell'ora il PC e' spento, parte appena lo accendi (opzione "esegui appena possibile").
schtasks /Create /TN "Conti deposito - aggiornamento tassi" /TR "\"%~dp0aggiorna.bat\" auto" /SC DAILY /ST 08:45 /F
powershell -NoProfile -Command "$s=New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries; Set-ScheduledTask -TaskName 'Conti deposito - aggiornamento tassi' -Settings $s | Out-Null; 'Recupero dei giri persi: attivo'"
echo Fatto: aggiornamento ogni giorno alle 8:45 (sostituisce l'eventuale attivita gia creata).
echo Per toglierla: schtasks /Delete /TN "Conti deposito - aggiornamento tassi" /F
pause
