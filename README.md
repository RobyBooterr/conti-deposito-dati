# Conti deposito: dati

Tassi dei conti deposito italiani, letti dai fogli informativi e dalle pagine ufficiali delle banche.
`data.json` è il file che l'app "Conti Deposito" scarica con il pulsante **Aggiorna dati**.

Dati indicativi: verificare sempre le condizioni sul sito della banca. Non è consulenza finanziaria.

- `data/rates.json` dati correnti (fonte, data documento, note per ogni prodotto)
- `data/history/AAAA-MM-GG.json` fotografie per la scheda Variazioni
- `data/manual.json` correzioni a mano (vince sui dati raccolti)
- `tools/build.py` rigenera `data.json`
