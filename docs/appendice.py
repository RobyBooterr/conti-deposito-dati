#!/usr/bin/env python3
"""Genera l'appendice del manuale (codice degli script di estrazione.exe con i commenti) e la inserisce
in docs/manuale.html tra <!--APPENDICE--> e <!--/APPENDICE-->. Le sezioni si trovano dal testo della riga
iniziale, quindi restano giuste anche se il codice cambia: se una riga non si trova più lo script si ferma."""
import html
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
T = ROOT / "tools"

# (file, descrizione del file, [(riga iniziale, titolo, cosa fa, dati in ingresso, risultato)])
FILES = [
("scrape.py", "Il programma principale: è lui che parte quando si lancia estrazione.exe (aggiorna.bat). Coordina tutto il giro giornaliero e chiama gli altri script.", [
 ('#!/usr/bin/env python3', "Intestazione, librerie e percorsi",
  "Descrive le regole di prudenza, carica le librerie e gli altri script, attiva i certificati di Windows (truststore, per la rete della banca con ispezione SSL) e decide dove stanno i file: nella versione .exe tutto è accanto all'eseguibile.",
  "Nessuno.", "Costanti: cartella dei dati (data\\), file delle ancore (scrape_state.json), file locale del PC (stato_pc.json), indirizzo di ConfrontaConti."),
 ('def main() -> None:', "Avvio del giro: tassi, fonti e conti eliminati",
  "Legge i tassi attuali e l'elenco delle fonti, unisce le modifiche fatte a mano nella scheda Fonti (fonti.js) e toglie i conti eliminati.",
  "data\\rates.json, sources.json, fonti.js (se c'è), stato_pc.json.", "In memoria: elenco delle fonti da leggere, conti eliminati, tabella dei prodotti."),
 ('    # conti aggiunti o completati a mano', "Conti aggiunti a mano con un link",
  "I conti inseriti nella scheda Da censire con un link e almeno un tasso entrano nel giro come gli altri. Se il link è lo stesso di una fonte già in elenco si legge una volta sola.",
  "censire.js, verifiche.js, manuali.js (dati scritti dalla pagina).", "Fonti in più da leggere; conti a mano trasformati in conti \"ufficiali\" da rileggere."),
 ('    def accept(p, field, col, new, where):', "Regola di accettazione di un tasso",
  "Ogni tasso letto passa da qui: se è uguale non cambia nulla; se è fuori da 0-10% viene rifiutato e segnalato (nessun limite alla variazione rispetto a prima); altrimenti viene registrato come variazione.",
  "Il conto, la durata, il valore nuovo e la fonte.", "\"uguale\", \"cambiato\" oppure rifiutato (riga in Da verificare nel log)."),
 ('    # 1) simulatori sui siti delle banche', "Lettura dai simulatori",
  "Prima fonte, quando c'è: i simulatori sui siti di illimity, Banca Ifis, ibonline e ViviBanca (vedi simulators.py). Un conto letto per intero dal simulatore non viene riletto dalle fonti successive.",
  "HTML delle pagine dei simulatori.", "Tassi aggiornati; conto segnato \"da verificare\" se il simulatore dà un valore anomalo."),
 ('    # 1 bis) simulatori generici', "Simulatori generici (senza regole apposta)",
  "Per le pagine elencate in GENERIC (simulators.py) scarica il codice della pagina, rilegge i tassi con i modelli ricavati (simgen.py), registra le durate nuove e ricalcola i modelli. Se la pagina non risponde non segnala nulla: valgono le altre fonti.",
  "Codice delle pagine dei simulatori, modelli salvati (scrape_state.json, voci \"sim:\").", "Tassi aggiornati, durate nuove, modelli aggiornati."),
 ('    # 2) pagine dei prodotti sul sito', "Lettura da pagine prodotto e fogli informativi con le ancore",
  "Per ogni fonte scarica il testo, rilegge i tassi con le ancore del giro precedente (solo se il documento è cambiato), poi ricalcola le ancore sul documento di oggi. Se un tasso non si ritrova, il conto resta con l'ultimo valore e va in Da verificare. Alla fine cerca le durate nuove (righe gemelle, vedi anchors.py) e crea la colonna.",
  "Testo di pagine e PDF (fetchtext.py), ancore salvate (scrape_state.json).", "Tassi aggiornati, ancore nuove, conti da verificare, colonne nuove."),
 ('    # durate nuove: restano', "Durate nuove da confermare",
  "Una durata comparsa da sola (riga gemella o simulatore) crea la colonna e resta \"da verificare\" finché qualcuno non la conferma nella scheda Da verificare.",
  "Conferme in verifiche.js.", "Avviso nel conto oppure conferma registrata."),
 ('    # conti aggiunti a mano: quello che si è riletto', "Salvataggi del giro, storico e log",
  "Salva sul PC quanto riletto dei conti a mano, controlla le banche nuove su ConfrontaConti (solo sul PC), scrive i tassi, la fotografia del giorno per le Variazioni, il riepilogo e i dati per la pagina. Sul PC cancella il vecchio file per le chat di IA.",
  "Risultati del giro.", "data\\rates.json, data\\history\\AAAA-MM-GG.json, data\\scrape_state.json, data\\last_run.md, stato_pc.json, data.js e data.json (build.py), data\\esecuzioni.log."),
 ('def fkey(x: dict) -> str:', "Unione delle fonti modificate a mano",
  "Unisce l'elenco delle fonti del pacchetto con le modifiche della scheda Fonti: indirizzi cambiati, aggiunti o tolti. Così un pacchetto nuovo porta le fonti aggiornate senza perdere le modifiche fatte in banca.",
  "sources.json e fonti.js.", "Elenco unico delle fonti."),
 ('def places() -> list:', "Lettura dei file scritti dalla pagina",
  "Trova i file salvati dalla pagina (nella cartella dell'exe o in quella indicata in rete.txt) e li legge: dati a mano, conferme, correzioni.",
  "censire.js, verifiche.js, manuali.js, rete.txt.", "Un dizionario per conto con tassi, link, nome e conferme."),
 ('def doc_type(url: str) -> str:', "Conti a mano da rileggere",
  "Prepara i conti della scheda Da censire con un link: un conto nuovo parte dai tassi riletti l'ultima volta su questo PC o, la prima volta, da quelli inseriti a mano, che servono a trovare dove stanno i tassi nella pagina.",
  "Dati a mano, stato_pc.json.", "Conti da leggere e fonti in più."),
 ('def cc_links(html_text: str) -> dict:', "Banche nuove su ConfrontaConti",
  "Legge l'elenco delle banche di ConfrontaConti (dal sito o, se bloccato, da una copia salvata con Ctrl+S), lo confronta con le banche in tabella e mette le nuove in \"Da completare\". Le banche ignorate dalla pagina non tornano.",
  "Pagina di ConfrontaConti, rates.json, fonti.js.", "Elenco \"da completare\" e stato del controllo nella pagina."),
 ('def load_overrides(sources: list) -> tuple:', "Lettura di fonti.js",
  "Cerca fonti.js (cartella dell'exe o rete.txt) e prepara l'elenco unico delle fonti; se il file manca o è rovinato usa sources.json.",
  "fonti.js, sources.json.", "Fonti da usare e informazioni mostrate nella scheda Fonti."),
 ('def log_run(esito: str) -> None:', "Registro delle esecuzioni e avvio",
  "Scrive una riga per ogni giro in data\\esecuzioni.log e avvia il programma; un errore imprevisto viene comunque registrato.",
  "Esito del giro.", "data\\esecuzioni.log."),
]),
("anchors.py", "Il cuore della lettura senza IA: le \"ancore\". Ricava con regole fisse dove stanno i tassi verificati in un documento e li ritrova nei giorni successivi; trova anche le durate nuove.", [
 ('"""Lettura dei tassi senza IA', "Etichette delle durate",
  "Riconosce le percentuali nel testo e le etichette di ogni durata (\"12 mesi\", \"1 anno\", \"360 giorni\", \"a vista\"…). Per una durata nuova costruisce l'etichetta da sola (es. 66 mesi) e ordina le colonne.",
  "Nessuno.", "Regole di riconoscimento."),
 ('def lines_of(text):', "Preparazione del testo",
  "Divide il testo in righe pulite (spazi, percentuali spezzate dai PDF) e indicizza le righe con percentuali: per ognuna tiene il \"contesto\" (la riga con le percentuali sostituite da §).",
  "Testo della fonte.", "Righe e indice delle percentuali."),
 ('def calibrate(text, products):', "Calibrazione: ricavare dove stanno i tassi",
  "Per ogni tasso già noto cerca nel documento le righe con quel valore e con l'etichetta della durata vicina; preferisce i candidati unici e, a parità, la stessa colonna della tabella già vista per quel conto.",
  "Testo e tassi attuali dei conti della fonte.", "Le ancore (riga, occorrenza, posizione nella riga) e l'elenco dei tassi non trovati."),
 ('def apply(text, anchors):', "Rilettura con le ancore",
  "Nel documento nuovo cerca la stessa riga e legge il numero nella stessa posizione, solo se accanto c'è ancora l'etichetta della durata: se la banca cambia impaginazione il numero sbagliato non viene preso.",
  "Testo nuovo e ancore.", "Tassi letti e ancore perse."),
 ('def _twin(ctx):', "Durate nuove: righe gemelle",
  "Se almeno due durate già lette di un conto stanno su righe uguali a parte il numero dei mesi (nella riga o in quella sopra), una riga uguale con un'altra durata è lo stesso conto a quella durata.",
  "Testo e ancore del giorno.", "Elenco delle durate nuove con il tasso e la riga trovata."),
]),
("fetchtext.py", "Scarica le fonti e ne ricava il testo, nello stesso modo per la calibrazione e per il controllo.", [
 ('"""Scarica una fonte', "Download e testo",
  "Scarica una pagina o un PDF presentandosi come un normale browser, riprova fino a 3 volte (con pause) se il sito non risponde, e trasforma l'HTML o il PDF (con pypdf) in righe di testo.",
  "Indirizzo della fonte.", "Testo della pagina o del PDF, oppure HTML grezzo per i simulatori."),
]),
("simulators.py", "Quattro lettori scritti apposta per i simulatori sui siti delle banche, dove i tassi stanno nel codice della pagina già abbinati alla durata.", [
 ('"""Lettura dei tassi dai simulatori', "Durate accettate",
  "Ogni durata da 1 a 120 mesi corrisponde a una colonna: una durata nuova del simulatore diventa una colonna nuova da confermare.",
  "Nessuno.", "Tabella mesi → colonna."),
 ('def illimity(html, get=None):', "Lettori dei singoli simulatori",
  "illimity (attributi dei pulsanti), Banca Ifis Rendimax, ibonline (pulsanti con mesi e tasso) e ViviBanca (array dei tassi nei file calc_*.js). Se la pagina cambia struttura il lettore non trova nulla e si usa il foglio informativo.",
  "HTML della pagina del simulatore.", "Tassi per conto e durata."),
 ('# url della pagina -> lettore', "Elenco dei simulatori",
  "Associa a ogni pagina il suo lettore (SIMULATORS) ed elenca i simulatori generici (GENERIC), letti con simgen.py senza regole apposta.", "Nessuno.", "Elenchi usati da scrape.py."),
]),
("simgen.py", "Simulatori generici: ricava con regole fisse dove stanno i tassi nel codice della pagina di un simulatore, partendo dai tassi già noti, senza regole scritte per ogni banca.", [
 ('"""Simulatori "generici"', "Principio e riconoscimento dei numeri",
  "Spiega il metodo e definisce come si riconoscono nel codice un tasso (3.6, 3,60, 0.036), un numero di mesi e la fine di un elemento (per non abbinare il tasso di una durata ai mesi di quella vicina).",
  "Nessuno.", "Regole di riconoscimento."),
 ('def _pattern(', "Modello del pezzo di codice",
  "Trasforma il pezzo di codice tra la durata e il tasso in un modello: il tasso diventa il valore da leggere, il numero dei mesi diventa {D}, gli altri decimali e i codici casuali diventano generici.",
  "Codice della pagina e posizione di tasso e mesi.", "Il modello (espressione regolare)."),
 ('def _month_cands(', "Ricerca dei candidati",
  "Per un tasso noto cerca nel codice tutti i numeri uguali con accanto, nello stesso elemento, il numero di mesi della durata.",
  "Codice della pagina, durata e tasso.", "Modelli candidati."),
 ('def calibrate(', "Calibrazione: ricavare i modelli",
  "Tiene solo i modelli che ridanno esattamente i tassi noti per almeno due durate dello stesso conto; per A vista e 33gg usa il nome del campo nel codice se è unico.",
  "Codice della pagina e tassi attuali.", "Modelli per conto e durata."),
 ('def apply(', "Rilettura e durate nuove",
  "Rilegge ogni giorno i tassi con i modelli (solo se tutti i punti trovati danno lo stesso valore) e trova lo stesso modello con altri numeri di mesi: sono le durate nuove.",
  "Codice della pagina e modelli.", "Tassi letti e durate nuove."),
]),
("edizioni.py", "Edizioni nuove dei fogli informativi: riconosce, con regole fisse, quando una banca pubblica il foglio dello stesso prodotto con un nome di file nuovo.", [
 ('"""Edizioni nuove', "Principio e date nel nome del file",
  "Spiega il metodo e ricava la data dell'edizione dal nome del file (31.12.2026, 2026_12_31, 31122026, ed. 12-2026, nov-2026).",
  "Indirizzo del foglio.", "Data dell'edizione, se c'è."),
 ('def base(', "Nome di base",
  "Toglie dal nome del file date, numeri, codici e mesi: due edizioni dello stesso foglio hanno lo stesso nome di base, il foglio di un altro prodotto no.",
  "Indirizzo del foglio.", "Nome di base."),
 ('def link_pdf(', "Link nelle pagine e scelta dell'edizione",
  "Raccoglie i link a PDF di una pagina e sceglie quello con lo stesso nome di base e la data più recente. Senza data nel nome non cambia nulla.",
  "Codice delle pagine della banca lette nel giro.", "Indirizzo dell'edizione nuova, se c'è."),
]),
("build.py", "Prepara i dati letti dalla pagina.", [
 ('"""Genera data.json', "Unione e pulizia dei dati",
  "Applica le correzioni facoltative di data\\manual.json, toglie i conti eliminati, aggiunge l'elenco delle fonti e le fotografie dei giorni per le Variazioni (solo quelle diverse dalla precedente).",
  "data\\rates.json, data\\manual.json, data\\history\\, sources.json, fonti_superate.json, scrape_state.json, data\\logos.json.", "data.json e data.js (letto da Confronta_conti.html)."),
]),
("template.html", "La pagina Confronta_conti.html: HTML (struttura), CSS (aspetto) e JavaScript (calcoli e funzioni). Nello zip è template.html con i dati inseriti dall'estrazione (data.js) e, nella versione della banca, l'indirizzo della dashboard; qui è stampato il modello, senza dati. Tutto gira nel browser: non c'è un server e non c'è IA.", [
 ('<!DOCTYPE html>', "Intestazione e stile (CSS)",
  "Titolo, icona e tutte le regole di aspetto: colori delle schede, tabella, riquadri, impaginazione per schermi larghi (schede e comandi a sinistra) e per il telefono.",
  "Nessuno.", "Aspetto della pagina."),
 ('<body>', "Struttura: intestazione, schede e comandi della Tabella",
  "Logo e titolo, data dell'aggiornamento, l'elenco delle schede (con Utilities che si apre) e i comandi della Tabella tassi: Cerca, Banca, e banca, filtri, Riferimento, Esporta Excel, Copia CSV.",
  "Nessuno.", "Gli elementi su cui lavora il JavaScript."),
 ('  <section class="view" id="v-chg"', "Struttura delle altre schede",
  "I contenitori di Variazioni, Statistiche, Offerte speciali, Banche considerate, Da verificare, Da censire e Da completare, con i loro comandi e testi di aiuto.",
  "Nessuno.", "Le schede, riempite poi dal JavaScript."),
 ('  <section class="view" id="v-info"', "Testo della scheda Info",
  "Il riassunto del funzionamento mostrato in Utilities > Info (consultazione, aggiornamento, lettura dei tassi, estrazione.exe, file, limiti, note per l'IT). Le parti con class=\"apponly\" riguardano solo app e versione web e nella versione PC sono nascoste.",
  "Nessuno.", "Testo della scheda Info."),
 ('  <section class="view" id="v-chk"', "Struttura di Controllo e Fonti",
  "Comandi e tabelle delle schede Controllo (Excel rilevato a mano) e Fonti (indirizzi letti dall'estrazione).",
  "Nessuno.", "Le due schede."),
 ('<script>if(window.KIT)', "Dati e salvataggi a mano",
  "Legge i dati (data.js) e i file scritti dalla pagina; salva le schede Da censire e Da verificare in censire.js e verifiche.js nella cartella (con copia in backup\\), oppure li scarica nei Download se Edge non può scrivere.",
  "data.js, censire.js, verifiche.js, manuali.js, fonti.js.", "File salvati nella cartella e messaggi per l'utente."),
 ('const confOk=', "Applicazione dei dati a mano",
  "Unisce ai dati letti in automatico gli inserimenti, le conferme e le correzioni a mano; una conferma vale solo finché i dati automatici non cambiano.",
  "Dati automatici e dati a mano.", "I conti come compaiono in tabella, con etichette e note."),
 ('function color(t)', "Tabella tassi",
  "Colori per colonna (rosso → verde), scelta delle righe secondo i comandi (fino a 2 banche, riferimento sempre visibile), costruzione della tabella con media, mediana, massimo e minimo.",
  "Conti e comandi.", "La Tabella tassi."),
 ('async function loadXlsx', "Esporta Excel",
  "Crea il file Excel con la libreria inclusa (exceljs.min.js): tabella colorata, statistiche e variazioni; lo salva o lo scarica.",
  "Tabella e dati.", "File .xlsx."),
 ('const NOW=', "Variazioni",
  "Ricostruisce i tassi di ogni giorno dalle fotografie salvate (con gli inserimenti a mano fino a quel giorno) e confronta due date: rialzi, ribassi, durate nuove o tolte.",
  "Fotografie dei giorni (history) e dati a mano.", "Scheda Variazioni e numero sulla scheda."),
 ('function renderOff', "Offerte speciali e Banche considerate",
  "Elenco delle promozioni con condizioni e fonte; elenco delle banche incluse, aggiunte, tolte ed escluse con il motivo.",
  "Conti e universo delle banche.", "Le due schede."),
 ('// App Android:', "Rilettura dal telefono (solo app Android)",
  "Nell'app il telefono rilegge le pagine delle banche che GitHub non raggiunge, con lo stesso metodo delle ancore di anchors.py. Nella versione PC questa parte non si attiva.",
  "Ancore e pagine delle banche.", "Tassi riletti dal telefono."),
 ('function needs(p)', "Da verificare e Da censire",
  "Costruisce i riquadri dei conti da verificare (con conferma, correzione e nota) e di quelli senza dati (con tassi, link e nota); il pulsante ✎ della tabella porta il conto in cima a Da verificare.",
  "Conti e dati a mano.", "Le due schede."),
 ('// ---- Statistiche', "Statistiche",
  "Sceglie il campione (tutte le banche, elenco iniziale, solo siti delle banche o banche scelte) e calcola posizione, mediana, percentili e migliore per ogni durata, con il grafico.",
  "Conti e comandi delle Statistiche.", "Riquadri e grafico."),
 ('function refreshAll', "Avvio ed eventi dei pulsanti",
  "Ridisegna tutte le schede e collega i pulsanti di Da censire e Da verificare (salva, aggiungi, importa da backup, annulla).",
  "Azioni dell'utente.", "Schede aggiornate e file salvati."),
 ('// Scheda Fonti', "Fonti",
  "Mostra l'elenco delle fonti unendo sources.json e le modifiche a mano; permette di cambiare, togliere o aggiungere indirizzi ed eliminare una banca; salva in fonti.js.",
  "sources.json (dentro data.js) e fonti.js.", "fonti.js nella cartella."),
 ('// Scheda Da completare', "Da completare",
  "Banche nuove trovate dall'estrazione su ConfrontaConti e conti a mano senza link, con i pulsanti per aggiungere un conto o ignorare la banca.",
  "Dati dell'estrazione e fonti.js.", "Scheda Da completare."),
 ('// scheda Info: numeri', "Numeri della scheda Info",
  "Inserisce nella scheda Info i numeri del giorno (prodotti, banche, fonti, durate).", "Dati.", "Testo della scheda Info."),
 ('// Scheda Controllo', "Controllo",
  "Legge un Excel di tassi rilevati a mano, abbina ogni riga a un conto (codice, nome o somiglianza) e mostra le differenze con i dati del programma di quel giorno; non cambia nessun dato.",
  "File Excel scelto dall'utente e fotografie dei giorni.", "Tabella delle differenze ed Excel delle differenze."),
 ('// numeri sulle schede', "Numeri sulle schede, avvisi e impaginazione",
  "Numeri rossi sulle schede (escludendo i conti confermati), pulsante della dashboard (solo versione della banca), avviso se i dati sono vecchi, avviso di modifiche non salvate, ultima scheda aperta e spostamento dei comandi nella colonna di sinistra sugli schermi larghi.",
  "Stato della pagina.", "Pagina pronta all'uso."),
]),
]


def short(line):
    """Le immagini incluse nella pagina (logo, icona) sono lunghe migliaia di caratteri: si stampa solo l'inizio."""
    return re.sub(r"(data:image/[a-z]+;base64,)([A-Za-z0-9+/=]{40})[A-Za-z0-9+/=]+",
                  lambda m: m.group(1) + m.group(2) + f"… [immagine, {len(m.group(0))} caratteri]", line)


def main():
    out = ['<h2 id="appendice">Appendice: il codice del programma</h2>',
           "<p>Qui c'è il codice completo dei sette script Python contenuti in estrazione.exe e della pagina Confronta_conti.html. "
           "Ogni script è diviso in sezioni; prima di ogni sezione un riquadro dice cosa fa, con quali dati lavora e cosa produce. "
           "I numeri a sinistra sono i numeri di riga del file. Le righe che iniziano con # e i testi tra \"\"\" sono commenti già presenti nel codice.</p>"]
    for k, (fname, desc, secs) in enumerate(FILES, 1):
        lines = (T / fname).read_text(encoding="utf-8").splitlines()
        starts = []
        for marker, *rest in secs:
            i = next((n for n, l in enumerate(lines) if l.startswith(marker)), None)
            if i is None:
                raise SystemExit(f"{fname}: riga non trovata: {marker}")
            starts.append(i)
        if starts[0] != 0:
            starts[0] = 0
        assert starts == sorted(starts), f"{fname}: sezioni non in ordine"
        out.append(f'<h3 class="ap">A.{k} {fname} <span class="small">({len(lines)} righe)</span></h3><p>{html.escape(desc)}</p>')
        for j, (marker, title, cosa, inp, res) in enumerate(secs):
            a, b = starts[j], (starts[j + 1] if j + 1 < len(secs) else len(lines))
            code = "\n".join(f'<span class="ln">{n + 1:4d}</span> {html.escape(short(lines[n]))}' for n in range(a, b))
            out.append(f'<div class="apbox"><b>{html.escape(title)}</b> <span class="small">(righe {a + 1}-{b})</span><br>'
                       f'<b>Cosa fa:</b> {html.escape(cosa)}<br><b>Dati in ingresso:</b> {html.escape(inp)}<br>'
                       f'<b>Risultato:</b> {html.escape(res)}</div><pre class="code">{code}</pre>')
    m = ROOT / "docs" / "manuale.html"
    s = m.read_text(encoding="utf-8")
    block = "<!--APPENDICE-->\n" + "\n".join(out) + "\n<!--/APPENDICE-->"
    if "<!--APPENDICE-->" in s:
        s = re.sub(r"(?s)<!--APPENDICE-->.*<!--/APPENDICE-->", lambda _: block, s)
    else:
        s = s.replace("</body>", block + "\n</body>")
    m.write_text(s, encoding="utf-8")
    print("Appendice aggiornata:", sum(len((T / f).read_text(encoding='utf-8').splitlines()) for f, *_ in FILES), "righe")


if __name__ == "__main__":
    main()
