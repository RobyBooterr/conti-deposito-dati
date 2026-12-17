@echo off
rem Crea sul desktop il collegamento "Confronto Conti Deposito" alla pagina in questa cartella,
rem con l'icona ContiDeposito.ico. Va lanciato una volta da ogni utente (anche dentro Citrix).
chcp 65001 >nul
set "D=%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$d=[Environment]::GetFolderPath('Desktop'); $s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d 'Confronto Conti Deposito.lnk')); $s.TargetPath='%D%Confronta_conti.html'; $s.WorkingDirectory='%D%'; $s.IconLocation='%D%ContiDeposito.ico,0'; $s.Description='Confronto tassi conti deposito'; $s.Save()"
if errorlevel 1 (echo ERRORE: collegamento non creato & pause & exit /b 1)
echo Collegamento "Confronto Conti Deposito" creato sul desktop.
pause
