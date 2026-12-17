@echo off
rem Copia nella cartella di rete solo i file che servono alla pagina.
rem La cartella di destinazione va scritta (una sola riga) nel file destinazione.txt, per esempio:
rem   \\server\condivisa\ConfrontoConti
cd /d "%~dp0"
if not exist destinazione.txt (
  echo Manca destinazione.txt: scrivici il percorso della cartella di rete. & exit /b 1
)
set /p DEST=<destinazione.txt
echo ==== Copia in "%DEST%" %date% %time% >> log.txt
for %%F in (index.html data.js exceljs.min.js) do copy /Y "%%F" "%DEST%\%%F" >> log.txt 2>&1 || goto errore
echo Copia riuscita in %DEST% >> log.txt
echo Copia riuscita in %DEST%
exit /b 0
:errore
echo ERRORE: copia non riuscita in %DEST% >> log.txt
echo ERRORE: copia non riuscita in %DEST%
exit /b 1
