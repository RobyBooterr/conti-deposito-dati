# Istruzioni per la verifica dei tassi

Queste istruzioni servono a chiunque aggiorni i dati: una persona, Claude, Copilot o un altro assistente.
Il controllo automatico giornaliero fa già la maggior parte del lavoro. La verifica a mano serve per
quello che lo script non può fare: banche nuove, promozioni, documenti con un'impaginazione cambiata.

## Quando farla

Una volta a settimana, oppure quando `data/last_run.md` elenca righe in "Da verificare".

## Quali banche seguire

1. Si seguono tutte le banche con un conto deposito presenti su Confronta Conti:
   https://www.confrontaconti.it/banche-conti/banche-confrontate-confronta-conti.aspx
2. Se una banca sparisce da Confronta Conti, **non si toglie**: si continua a seguirla
   prendendo i dati dal suo sito. Va aggiunta a `universe.left` in `data/rates.json`.
3. Una banca nuova va aggiunta a `universe.confrontaconti` e i suoi prodotti a `products`. Le banche in `excluded` (es. Fideuram Direct e Webank, tolte il 23/12/2026) non si seguono e non si aggiungono di nuovo, anche se restano su Confronta Conti.
4. Sono escluse le app e i broker senza un conto deposito vincolato (elenco in `universe.excluded`).

## Da dove prendere i tassi

- Prima scelta: il **foglio informativo** in vigore (PDF) o la pagina ufficiale della banca.
  In questo caso `kind` è `"ufficiale"` e `source` è il link del documento.
- Solo se il sito della banca non è leggibile: un comparatore (Facile.it, SOStariffe, ecc.).
  In questo caso `kind` è `"secondaria"` e nelle `notes` si scrive da dove viene il dato.
- **Regola (17/12/2026): il foglio informativo ha sempre la precedenza sui comparatori**, anche se
  è vecchio o se il comparatore riporta tassi diversi. Se il foglio sembra superato, si usa comunque e si
  scrive il dubbio in `verify` (il conto finisce nella scheda Da verificare). Un comparatore si usa solo se
  la banca non pubblica né foglio informativo né pagina con i tassi.
- Non inventare mai un tasso. Se non si trova, `kind` diventa `"non trovato"` e `rates` resta vuoto.
- I tassi sono **lordi annui**, scritti in percentuale come numero (3,25% diventa `3.25`).

## Ordine delle fonti 

1. **Simulatore sul sito della banca** (`tools/simulators.py`): quando la pagina contiene i tassi del
   simulatore in forma leggibile, un piccolo lettore dedicato li prende da lì. Oggi: illimity, Banca Ifis,
   Imprebanca, ViviBanca.
2. **Pagina del prodotto sul sito** (`tools/sources.json`, `"type": "pagina"`).
3. **Foglio informativo** (`"type": "foglio informativo"`), come riserva.

Lo script segue quest'ordine: un dato letto da una fonte non viene sovrascritto da quelle successive.
Alcuni simulatori caricano i tassi con JavaScript da un servizio a parte (Conto Rifugio,
ContoForte, Banca Progetto, Banca Sistema, ING, Conto Twist, AideXa): per collegarli
serve trovare quel servizio e scrivere un lettore in `simulators.py`.

## Come è fatto un prodotto in `data/rates.json`

```json
{
  "id": "banca-prodotto",            // unico, minuscolo, non cambiarlo più
  "bank": "Nome banca",
  "product": "Nome del conto / variante",
  "rates": {"av": 0.5, "3m": 2.5, "12m": 3.0},
  "promo": {"12m": 3.5},             // tassi promozionali (facoltativo)
  "offer": "Testo breve dell'offerta speciale, con la scadenza",   // facoltativo
  "kind": "ufficiale",
  "source": "https://...",
  "doc_date": "2026-12-16",          // data del documento
  "notes": "condizioni, vincoli, importi minimi",
  "on_cc": true,                      // presente su Confronta Conti
  "initial": true                     // banca presente nell'elenco iniziale (16/12/2026); per le banche nuove: false
}
```

Colonne ammesse: `av` (a vista), `33g`, `1m`, `3m`, `4m`, `6m`, `9m`, `12m`, `18m`, `24m`, `30m`, `36m`, `42m`, `48m`, `50m`, `54m`, `60m`, `72m`
(dal 29/12/2026, tutte le durate offerte dalle banche seguite, per esempio Conto Rifugio 50 e 72 mesi).
Una durata che non ha colonna va aggiunta come colonna nuova (rates.json `columns`, anchors.LABELS, simulators.MONTHS, weekly.COLS e la copia LAB nel template), non messa nella più vicina; 185 o 364 giorni restano 6m e 12m.

## Procedura

1. Leggi `data/last_run.md` e sistema prima le righe "Da verificare".
2. Per ogni banca apri la fonte (`source`). Se c'è un foglio informativo più recente, aggiorna
   `source`, `doc_date`, `rates` e `promo`. Se la fonte è nuova, aggiorna anche `tools/sources.json`
   (url, banca, id dei prodotti che contiene).
   Per ogni conto controllato a mano sul sito (soprattutto quelli che GitHub non riesce a leggere: BBVA, Guber,
   Cherry, Finint…) metti `"verified_on": "AAAA-MM-GG"`: lo script lo considera verificato per 8 giorni, poi
   torna "da verificare" (un conto non riletto in automatico da più di 3 giorni va sempre da verificare).
   Se il conto ha `da_controllare` (documento cambiato o valore rifiutato) e i tassi sono giusti, togli il campo.
   Per una promozione, la data di fine va scritta nella nota `offer` ("fino al GG/MM/AAAA", "entro il …") o nel
   campo `promo_fino`: passata la data lo script cerca una proroga sulla pagina della banca e, se la trova, aggiorna da solo la nota
   (campo `prorogata`); altrimenti toglie la promozione dalla tabella (`promo_scaduta`) senza mandare il conto da verificare.
   Nel controllo del lunedì controlla le note che lo script ha prorogato o fatto scadere.
3. Controlla l'elenco di Confronta Conti, alla ricerca di banche nuove o uscite.
4. Aggiorna le offerte speciali (`offer`). Togli quelle scadute. Regola (18/12/2026): se trovi una
   promozione, anche solo sulla pagina prodotto della banca, usala in tabella mettendo il tasso in `promo`
   e spiegando condizioni, scadenza e fonte in `offer`.
5. Metti in `checked_on` la data di oggi e salva una copia del file in `data/history/AAAA-MM-GG.json`:
   serve alla scheda "Variazioni" dell'app.
6. Esegui `python3 tools/build.py` per rigenerare `data.json`, poi fai il commit su `main`.
   L'app vedrà i dati nuovi alla prossima pressione di "Aggiorna dati".

Un dato corretto a mano non viene sovrascritto dal controllo automatico: lo script ricalcola
le sue "ancore" sui valori che trova in `rates.json`. Per una correzione che deve vincere
sempre (per esempio su una banca che lo script legge male) usa `data/manual.json`.

## Controllo settimanale con una chat di IA (gratuita)

Dal 29/12/2026 `estrazione.exe` (pacchetto Windows) NON crea più questo testo: il programma del PC è del tutto
indipendente dall'IA. Dal repository si ottiene ancora, a richiesta, con `python tools/scrape.py --settimanale` (file `data/controllo-settimanale.txt`). Il testo contiene istruzioni,
tassi registrati ed estratti delle fonti: va incollato in una chat (Copilot, Gemini, Claude). L'IA segnala
soltanto; i valori si correggono dopo averli visti sul sito della banca.

## Convenzioni delle colonne

- "A vista": somme libere, disponibili subito.
- "1m": vincolo di 1 mese, diverso dal 33gg (che è il preavviso).
- "33gg": conti con preavviso di 32-33 giorni per riavere le somme (Ifis Like, Cherry Recall, AideXa Flexi,
  Conto Progetto, Fineco CashPark Svincolabile). Decisione del 16/12/2026.
- Non usare l'Excel interno per riempire i buchi: i conti senza dati vanno nella scheda "Da censire".

## Analisi AI Act nel manuale
A ogni modifica del programma (script in tools/, pagina, pacchetto) aggiorna il capitolo 4 di docs/manuale.html
("Analisi rispetto all'AI Act"), solo per il programma PC: data e versione in testa, tabella 4.1 se cambia il
modo di leggere i dati, azioni ancora aperte in 4.4 (le modifiche già fatte non si elencano). Se si aggiunge un modello di IA, il programma consiglia
prodotti o tratta dati di clienti, la conclusione va rifatta da capo (4.5). Poi rigenera appendice e PDF.
