#!/usr/bin/env python3
"""Controllo automatico giornaliero, senza IA.

Per ogni fonte di sources.json: scarica il documento, rilegge i tassi con le ancore
(tools/anchors.py), aggiorna data/rates.json e rigenera data.json.
Regole di prudenza:
- un tasso fuori 0-10% non viene accettato (nessun limite alla variazione da un giorno all'altro);
- se un dato non si riesce a rileggere il prodotto resta col valore dell'ultima verifica
  e viene marcato "da verificare" (campo stale), così l'app lo segnala;
- dopo ogni giro le ancore vengono ricalcolate sul documento nuovo;
- un conto non riletto da più di OLD_AUTO giorni (o mai riletto) va "da verificare", qualunque sia il motivo;
- se in un documento cambiato non si ritrova la posizione di un tasso, o un valore viene rifiutato, il conto resta
  "da verificare" (campo da_controllare) finché qualcuno non lo conferma, anche se nei giri successivi tutto torna;
- una promozione con la data di fine passata esce dalla tabella e dalle medie (campo promo_scaduta), a meno che la
  pagina della banca non riporti una data successiva: allora la nota prende da sola la nuova data (proroga).
Scrive data/last_run.md e, a ogni giro, la fotografia del giorno in data/history/ (serve al confronto tra date).
"""
import datetime as dt
import hashlib
import os
import json
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from build import build  # noqa: E402
try:  # usa i certificati di Windows/macOS (proxy aziendali con ispezione SSL)
    import truststore
    truststore.inject_into_ssl()
except ImportError:
    pass
from anchors import apply, calibrate, new_durations, sort_cols  # noqa: E402
from fetchtext import fetch_raw, fetch_text  # noqa: E402
import edizioni  # noqa: E402
from simulators import GENERIC, SIMULATORS  # noqa: E402
import simgen  # noqa: E402

if getattr(sys, "frozen", False):  # versione .exe per Windows: tutto accanto all'eseguibile
    HERE = Path(sys.executable).resolve().parent
    OUT = HERE / "data.json"
else:
    OUT = HERE.parent / "data.json"
DATA = HERE.parent / "data" if not getattr(sys, "frozen", False) else HERE / "data"
STATE = DATA / "scrape_state.json"
OLD_AUTO = 3     # giorni: un conto non riletto in automatico da più di tanto va in Da verificare
OLD_HAND = 8     # giorni: lo stesso per un conto verificato a mano (controllo settimanale, campo verified_on)
# dati che restano solo sul PC (conti aggiunti a mano già riletti, banche nuove di ConfrontaConti): fuori da data\,
# così un pacchetto nuovo, che sostituisce data\, non li cancella
LOCAL = HERE / "stato_pc.json" if getattr(sys, "frozen", False) else HERE.parent / "stato_locale.json"
CC_URL = "https://www.confrontaconti.it/banche-conti/banche-confrontate-confronta-conti.aspx"


def main() -> None:
    for stream in (sys.stdout, sys.stderr):  # su Windows la console non è UTF-8
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    today = dt.date.today().isoformat()
    rates = load_rates()
    promo0 = {p["id"]: dict(p.get("promo") or {}) for p in rates["products"]}  # tassi promo prima del giro (proroghe)
    sources = json.loads((HERE / "sources.json").read_text(encoding="utf-8"))
    base_sources = sources
    sources, src_info = load_overrides(sources)
    if src_info:
        print(f"Fonti modificate a mano: uso {src_info['file']} (salvato da {src_info.get('by') or '?'} il {src_info.get('date') or '?'})")
    # conti eliminati (rates.json "excluded" e scheda Fonti): le loro fonti non si leggono
    gone = {x["id"] for x in rates.get("excluded", []) if isinstance(x, dict) and x.get("id")}
    gone |= {x["id"] for x in (src_info or {}).get("removed", [])}
    if gone:
        sources = [{**s, "products": [p for p in s["products"] if p not in gone]} for s in sources]
        sources = [s for s in sources if s["products"]]
        print(f"Conti eliminati, non letti: {', '.join(sorted(gone))}")
    state = {}
    if STATE.exists():
        try:
            state = json.loads(STATE.read_text(encoding="utf-8"))
        except ValueError:  # file rovinato (es. PC spento mentre scriveva): si ricalibra tutto da capo
            print(f"ATTENZIONE: {STATE.name} rovinato, riparto dalle posizioni ricalcolate oggi")
    texts = {}
    P = {p["id"]: p for p in rates["products"]}
    # gli avvisi calcolati a fine giro (durate nuove, avvisi da controllare, promozioni scadute, conti vecchi) si ricalcolano
    # ogni volta: si riparte dall'avviso "di base" del giro precedente
    for p in rates["products"]:
        if "stale_base" in p:
            b = p.pop("stale_base")
            if b:
                p["stale"] = b
            else:
                p.pop("stale", None)
    changes, problems = [], []
    local = {}
    try:
        local = json.loads(LOCAL.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    # conti aggiunti o completati a mano (scheda Da censire) con un link: si rileggono ogni giorno come gli altri
    M = load_manual()
    hand, extra = add_hand(rates, P, M, local, gone, sources, today, problems)
    if extra:
        # stesso indirizzo di una fonte già in elenco: un'unica lettura (le ancore si salvano per indirizzo)
        sources = [dict(s) for s in sources]
        for e in extra:
            same = next((s for s in sources if s["url"] == e["url"]), None)
            if same:
                same["products"] = same["products"] + e["products"]
            else:
                sources.append(e)
        base_sources = base_sources + extra
        print(f"Conti aggiunti a mano con un link, riletti in automatico: {len(hand)}")
    # un conto senza dati automatici a cui è stata data una fonte (scheda Fonti): si legge partendo dai tassi inseriti a mano
    for s in sources:
        for i in s["products"]:
            p = P.get(i)
            if p and p.get("kind") != "ufficiale" and i not in gone:
                r0 = {k: v for k, v in ((M.get(i) or {}).get("rates") or {}).items() if v is not None}
                if p.get("rates") or r0:
                    p["rates"] = p.get("rates") or r0
                    p["kind"] = "ufficiale"

    def flag(p, key, msg):
        """Avviso che resta finché qualcuno non conferma il conto (verifiche.js) dopo la data dell'avviso."""
        p.setdefault("da_controllare", {}).setdefault(key, {"dal": today, "msg": msg})

    def accept(p, field, col, new, where):
        """Applica un tasso letto. -> "uguale", "cambiato" o "" (rifiutato perché fuori da 0-10%)."""
        old = (p.get(field) or {}).get(col)
        if old is not None and abs(new - old) < 1e-9:
            return "uguale"
        if not (0 <= new <= 10):
            problems.append(f"{p['bank']} – {p['product']} {col}: letto {new} (prima {old}) da {where}, non accettato")
            flag(p, f"rifiutato:{field}:{col}:{new}",
                 f"il {dit(today)} la fonte riporta {fmt(new)}% a {lab(col)} (prima {fmt(old)}%): valore non accettato perché fuori da 0-10%")
            return ""
        p.setdefault(field, {})[col] = new
        changes.append(f"{p['bank']} – {p['product']} {col}: {old} → {new} ({where})")
        return "cambiato"

    # 1) simulatori sui siti delle banche: prima fonte quando ci sono
    covered = set()   # prodotti letti per intero
    done = set()      # (prodotto, campo, colonna) già letti da una fonte precedente: non si sovrascrivono
    for sim in SIMULATORS:
        if sim.get("products") and set(sim["products"]) <= gone:
            continue
        try:
            vals = sim["read"](fetch_raw(sim["url"]), fetch_raw)
        except Exception as e:
            vals = {}
            problems.append(f"{sim['bank']}: simulatore non raggiungibile ({str(e)[:80]}), uso il foglio informativo")
        if not vals:
            problems.append(f"{sim['bank']}: nessun tasso letto dal simulatore, uso il foglio informativo")
        for pid, fields in vals.items():
            p = P.get(pid)
            if not p or pid in gone:
                continue
            ok = all([accept(p, f, c, v, "simulatore") for f, cols in fields.items() for c, v in cols.items()])
            done |= {(pid, f, c) for f, cols in fields.items() for c in cols}
            if p.get("source") != sim["url"]:
                p["fi_source"] = p.get("source")
                p["source"] = sim["url"]
            p["kind"] = "ufficiale"
            p["doc_date"] = today
            p["auto_checked"] = today
            if ok:
                p.pop("stale", None)
            else:
                p["stale"] = f"Il {today} il simulatore ha dato un valore anomalo: dato da ricontrollare"
            covered.add(pid)

    # 1 bis) simulatori generici: il programma ricava con regole fisse dove stanno i tassi nel codice della pagina
    #        (tools/simgen.py). Una durata letta qui non viene riletta dalle fonti successive.
    for g in GENERIC:
        prods = [P[i] for i in g["products"] if i in P and i not in gone and i not in covered]
        if not prods:
            continue
        try:
            raw = fetch_raw(g["url"])
        except Exception:
            continue  # pagina bloccata o irraggiungibile: valgono le altre fonti, senza segnalazioni
        key = "sim:" + g["url"]
        st = state.get(key, {})
        sha = hashlib.sha256(raw.encode()).hexdigest()
        prev = st.get("anchors") or simgen.calibrate(raw, prods)
        vals, newd = simgen.apply(raw, prev)
        if sha != st.get("sha"):
            for p in prods:
                for field, cols in vals.get(p["id"], {}).items():
                    for col, v in cols.items():
                        if accept(p, field, col, v, "simulatore") == "cambiato":
                            p["doc_date"] = today
        for p in prods:
            for field, cols in vals.get(p["id"], {}).items():
                done |= {(p["id"], field, c) for c in cols}
            if vals.get(p["id"]):
                p["auto_checked"] = today
        for pid, field, col, v in newd:
            p = P[pid]
            if col not in (p.get(field) or {}) and accept(p, field, col, v, "simulatore") == "cambiato":
                p.setdefault("nuove_durate", {})[col] = today
        new = simgen.calibrate(raw, prods)
        for pid, fs in prev.items():  # tiene i modelli che oggi non si ritrovano: la pagina può tornare com'era
            for f, cs in fs.items():
                for c, a in cs.items():
                    new.setdefault(pid, {}).setdefault(f, {}).setdefault(c, a)
        n = sum(len(cs) for fs in vals.values() for cs in fs.values())
        if n:
            print(f"Simulatore {g['bank']}: {n} tassi letti dal codice della pagina")
        state[key] = {"sha": sha, "anchors": new, "checked": today}

    # 2) pagine dei prodotti sul sito, poi fogli informativi (sources.json è già in quest'ordine):
    #    un prodotto letto per intero da una fonte non viene riletto dalle successive

    empty, read_ok = set(), set()
    # edizioni nuove dei fogli informativi già trovate nei giri precedenti (vecchio indirizzo -> nuovo)
    ediz = state.setdefault("edizioni", {})
    for k, x in enumerate(sources):
        u, seen = x["url"], set()
        while u in ediz and u not in seen:
            seen.add(u)
            u = ediz[u]
        if u != x["url"]:
            sources[k] = {**x, "url": u}
    ediz_diag = []
    for k, s in enumerate(sources):
        prods = [P[i] for i in s["products"] if i in P and P[i].get("kind") == "ufficiale" and i not in covered]
        if not prods:
            continue
        orig_url = s["url"]
        cambiata = False  # fonte con un indirizzo nuovo (edizione nuova o link cambiato a mano): tutti i tassi vanno ritrovati
        if doc_type(s["url"]) == "foglio informativo" and edizioni.edizione(s["url"]):
            s2, avviso = nuova_edizione(s, sources, prods, state, changes, ediz_diag, today)
            cambiata = s2["url"] != s["url"]
            for p in prods if cambiata else []:  # l'edizione nuova ora si legge: l'avviso "foglio più recente" non serve più
                dc = {x: v for x, v in (p.get("da_controllare") or {}).items() if not x.startswith("edizione:")}
                if dc:
                    p["da_controllare"] = dc
                else:
                    p.pop("da_controllare", None)
            s = sources[k] = s2
            for p in prods if avviso else []:  # edizione nuova che non si legge: il foglio usato è superato
                if avviso[0] not in (p.get("edizioni_viste") or []):  # già confermata a mano: non si ripropone
                    flag(p, f"edizione:{avviso[0]}", avviso[1])
        try:
            text = fetch_text(s["url"])
            texts[s["url"]] = text
        except Exception as e:  # sito irraggiungibile: tutto resta com'è
            if s["url"] in state:  # prima funzionava: lo segnalo nell'app
                for p in prods:
                    p["stale"] = f"Fonte non raggiungibile il {today}"
            problems.append(f"{s['bank']}: fonte non raggiungibile ({str(e)[:80]})")
            continue
        st = state.get(s["url"], {})
        sha = hashlib.sha256(text.encode()).hexdigest()
        # fonte nuova scelta dalla scheda Fonti: le ancore si cercano con i tassi che si vedevano nella pagina
        # al salvataggio (compresi quelli confermati a mano), perché quelli letti dalla vecchia fonte possono essere diversi
        exp = (src_info or {}).get("expect") or {}
        calp = [dict(p, rates=exp[p["id"]].get("rates") or {}, promo=exp[p["id"]].get("promo") or {})
                if p["id"] in exp and p.get("source") != s["url"] and not st.get("anchors") else p for p in prods]
        prev = st.get("anchors") or calibrate(text, calp)[0]
        cambiata = cambiata or (not st.get("anchors") and any(
            p.get("source") != s["url"] and isinstance(state.get(p.get("source")), dict) for p in prods))
        if not st.get("anchors"):
            # link nuovo (es. nuova edizione del foglio informativo, con un indirizzo diverso): per i tassi che con i
            # valori noti non si ritrovano si provano le ancore della fonte di prima dello stesso conto; se la riga
            # è la stessa (es. "il tasso … di riferimento è 2,00%") il valore nuovo viene letto e passa dai controlli
            for p in prods:
                urls = [p.get("source"), p.get("fi_source")] + [u for u in state if u not in (p.get("source"), p.get("fi_source"))]
                for u in urls:
                    a = ((state.get(u) or {}).get("anchors") or {}).get(p["id"]) if u and u != s["url"] and isinstance(state.get(u), dict) else None
                    if not a or not is_anchor(a):  # solo ancore di testo (non i modelli dei simulatori o del codice)
                        continue
                    hit, _ = apply(text, {p["id"]: a})
                    for f, cs in (hit.get(p["id"]) or {}).items():
                        for c in cs:
                            if c not in (prev.get(p["id"]) or {}).get(f, {}):
                                prev.setdefault(p["id"], {}).setdefault(f, {})[c] = a[f][c]
                    break
        if sha != st.get("sha"):
            vals, gone_pos = apply(text, prev)
            moved = {}
            for k in gone_pos:  # documento cambiato e il tasso non è più dove stava: anche se lo si ritrova altrove, va guardato
                pid, field, col = k.split(".")
                if pid in P and (pid, field, col) not in done and pid not in covered and not (field == "promo" and expired(P[pid], today)):
                    moved.setdefault(pid, []).append(lab(col) + (" in promozione" if field == "promo" else ""))
            for pid, cols in moved.items():
                flag(P[pid], f"posizione:{today}",
                     f"il {dit(today)} il documento è cambiato e non si ritrova dove stava il tasso {', '.join(cols)}: "
                     f"controlla che il valore in tabella sia ancora quello giusto, poi conferma")
            for p in prods:
                for field in ("rates", "promo"):
                    for col, new in vals.get(p["id"], {}).get(field, {}).items():
                        if (p["id"], field, col) in done:
                            continue
                        if accept(p, field, col, new, s.get("type", "foglio informativo")) == "cambiato":
                            p["doc_date"] = today
        # ricalcola le ancore sul documento di oggi; un dato che non si ritrova più è "da verificare"
        new, missing = calibrate(text, prods)
        found = {pid for pid, fs in new.items() if any(fs.values())}  # conti di cui oggi si è ritrovato almeno un tasso
        incomplete = {m.split(".")[0] for m in missing}
        done |= {(pid, f, c) for pid, fs in new.items() for f, cs in fs.items() for c in cs}
        if cambiata:  # fonte nuova: un tasso del conto che non si ritrova non può restare "buono" in silenzio
            for p in prods:
                if p["id"] not in {pid for pid, fs in new.items() if any(fs.values())}:
                    continue
                manca = [lab(c) + (" in promozione" if f == "promo" else "") for f in ("rates", "promo")
                         for c in (p.get(f) or {}) if (p["id"], f, c) not in done and not (f == "promo" and expired(p, today))]
                if p.get("source") in (orig_url,) or p.get("source") not in {x["url"] for x in sources}:
                    p["source"] = s["url"]  # il link del conto nella tabella porta al foglio nuovo
                if manca:
                    flag(p, f"fonte nuova:{today}", f"il {dit(today)} la fonte è cambiata ({s['url']}) "
                         f"e non vi si ritrovano i tassi {', '.join(manca)}: controllali sul foglio nuovo, poi conferma")
        for p in prods:
            if p["id"] not in incomplete and new.get(p["id"]):
                covered.add(p["id"])
                if p.get("source") != s["url"] and (s.get("type") == "pagina" or p.get("source") not in {x["url"] for x in sources}):
                    p["fi_source"] = p.get("source")
                    p["source"] = s["url"]
                    if p.get("verify"):  # il dubbio riguardava la fonte precedente: ora i tassi vengono dalla nuova
                        p["notes"] = ((p.get("notes") or "") + " Nota sulla fonte precedente: " + p.pop("verify")).strip()
            elif p["id"] in exp and p.get("source") != s["url"]:
                problems.append(f"{p['bank']} – {p['product']}: dalla nuova fonte {s['url'][:80]} non si rileggono i tassi, restano quelli di prima")
            if p["id"] not in found:
                # la fonte risponde ma non contiene nessun tasso del conto (pagina anti-robot, "attiva JavaScript",
                # documento sbagliato): non vale come lettura (si segnala dopo, se nessun'altra fonte lo ha letto)
                empty.add(p["id"])
                continue
            read_ok.add(p["id"])
            p["auto_checked"] = today
            lost = [(f, c) for f, cols in prev.get(p["id"], {}).items() for c in cols
                    if c not in new.get(p["id"], {}).get(f, {})]
            for f, c in lost:  # tiene la vecchia ancora: se la banca torna al formato di prima si riaggancia
                new.setdefault(p["id"], {}).setdefault(f, {})[c] = prev[p["id"]][f][c]
            lost = [(f, c) for f, c in lost if not (f == "promo" and expired(p, today))]  # promozione finita: tolta dalla pagina
            if lost:
                p["stale"] = f"Il {today} il controllo automatico non ha ritrovato: " + ", ".join(c for _, c in lost)
                problems.append(f"{p['bank']} – {p['product']}: non ritrovato " + ", ".join(c for _, c in lost))
            else:
                p.pop("stale", None)
        state[s["url"]] = {"sha": sha, "anchors": new, "checked": today}
        # durate nuove (senza IA): righe gemelle di quelle già lette per lo stesso conto
        for pid, field, col, v, line in new_durations(text, new, set(rates["columns"])):
            p = P[pid]
            if col in (p.get(field) or {}):
                continue
            p.setdefault(field, {})[col] = v
            p.setdefault("nuove_durate", {})[col] = today
            if col not in rates["columns"]:
                rates["columns"] = sort_cols(rates["columns"] + [col])
                rates.setdefault("column_labels", {})[col] = col
                print(f"Durata nuova: colonna {col} aggiunta alla tabella")
            changes.append(f"{p['bank']} – {p['product']} {col}: durata nuova, {v}% (riga \"{line[:90]}\")")

    for pid in read_ok | covered | {d[0] for d in done}:  # riletto oggi: l'avviso "fonte senza tassi" dei giorni prima non vale più
        p = P.get(pid)
        if p and p.get("stale"):
            st_ = re.sub(r"Il \d\d/\d\d/\d{4} la fonte risponde ma non contiene i tassi del conto \(pagina vuota o anti-robot\?\)\.? ?", "", p["stale"]).strip()
            if st_:
                p["stale"] = st_
            else:
                p.pop("stale")
    for pid in empty - read_ok - covered - {d[0] for d in done}:  # letto da un simulatore: vale come lettura
        p = P[pid]
        p["stale"] = f"Il {dit(today)} la fonte risponde ma non contiene i tassi del conto (pagina vuota o anti-robot?)"
        problems.append(f"{p['bank']} – {p['product']}: nella fonte non si trova nessun tasso del conto")

    simx_start = time.monotonic()
    # 3) simulatori generici su TUTTE le pagine dei conti (anche quelle aggiunte a mano): ogni giorno il programma ricava con regole
    #    fisse dove stanno nel codice della pagina i tassi appena letti (servono almeno due durate note); se un giorno il testo
    #    non li ridà, li rilegge dal codice con quei modelli. Non serve per i fogli informativi PDF.
    for s in sources:
        if s.get("type") != "pagina" and re.search(r"pdf", s["url"], re.I):
            continue
        prods = [P[i] for i in s["products"] if i in P and i not in gone and P[i].get("kind") == "ufficiale"]
        if not prods:
            continue
        key = "simx:" + s["url"]
        st = state.get(key, {})
        try:
            raw = fetch_raw(s["url"])
        except Exception:
            continue
        # durate che oggi nessuna fonte ha riletto
        want = {(p["id"], f, c) for p in prods for f in ("rates", "promo") for c in (p.get(f) or {}) if (p["id"], f, c) not in done}
        if want and st.get("anchors"):
            vals, _ = simgen.apply(raw, st["anchors"])
            got = set()
            for p in prods:
                for field, cols in vals.get(p["id"], {}).items():
                    for col, v in cols.items():
                        if (p["id"], field, col) in want:
                            r = accept(p, field, col, v, "codice della pagina")
                            if r:
                                got.add((p["id"], field, col))
                                done.add((p["id"], field, col))
                                if r == "cambiato":
                                    p["doc_date"] = today
            for p in prods:
                mine = {(f, c) for i, f, c in got if i == p["id"]}
                if not mine:
                    continue
                p["auto_checked"] = today
                left = {(f, c) for i, f, c in want if i == p["id"] and not (f == "promo" and expired(p, today))} - mine
                if str(p.get("stale") or "").startswith((f"Il {today} il controllo automatico non ha ritrovato",
                                                          f"Il {dit(today)} la fonte risponde ma non contiene")) and not left:
                    p.pop("stale", None)  # il testo non li ridava, il codice della pagina sì
                print(f"{p['bank']} – {p['product']}: {len(mine)} tassi riletti dal codice della pagina")
        # modelli di oggi, partendo dai tassi appena confermati; si tengono quelli vecchi che oggi non si ritrovano.
        # Tempo massimo 10 secondi per pagina e 90 per tutto il giro: oltre si tiene quello ricavato nei giorni prima
        t0 = time.monotonic()
        if t0 - simx_start > 90:
            continue
        new = simgen.calibrate(raw, prods, deadline=t0 + 10)
        if time.monotonic() - t0 > 5:
            print(f"Codice della pagina {s['url'][:70]}: {time.monotonic() - t0:.0f} secondi")
        for pid, fs in (st.get("anchors") or {}).items():
            for f, cs in fs.items():
                for c, a in cs.items():
                    new.setdefault(pid, {}).setdefault(f, {}).setdefault(c, a)
        state[key] = {"anchors": new, "checked": today}

    for p in rates["products"]:
        p["stale_base"] = p.get("stale")
    # durate nuove: restano "da verificare" finché qualcuno non le conferma nella scheda Da verificare
    # (verifiche.js) o, nei dati di GitHub, finché il controllo del lunedì non toglie "nuove_durate"
    for p in rates["products"]:
        for field in ("rates", "promo"):  # anche quelle dei simulatori
            for col in (p.get(field) or {}):
                if re.fullmatch(r"\d+m", col) and col not in rates["columns"]:
                    rates["columns"] = sort_cols(rates["columns"] + [col])
                    rates.setdefault("column_labels", {})[col] = col
                    p.setdefault("nuove_durate", {}).setdefault(col, today)
                    print(f"Durata nuova: colonna {col} aggiunta alla tabella ({p['bank']})")
        nd = p.get("nuove_durate")
        if not nd:
            continue
        cd = conf_date(p, M)
        if cd and cd >= max(nd.values()):
            p.pop("nuove_durate")
            continue
        val = {**(p.get("rates") or {}), **(p.get("promo") or {})}
        dd = "/".join(reversed(min(nd.values()).split("-")))
        msg = ("Durata nuova letta in automatico (" + ", ".join(f"{c[:-1]} mesi {str(val.get(c)).replace('.', ',')}%" for c in nd)
               + ", dal " + dd + "): controlla sul sito della banca e conferma")
        add_stale(p, msg)
    # tassi che hanno un'ancora in qualche fonte (per la prima registrazione delle date di lettura)
    anchored = {(pid, f, c) for st in state.values() if isinstance(st, dict)
                for pid, fs in (st.get("anchors") or {}).items() for f, cs in fs.items() for c in cs}
    for p in rates["products"]:
        if p["id"] in gone:
            continue
        conf = conf_date(p, M)
        # avvisi che restano finché qualcuno non conferma il conto dopo la loro data
        dc = {k: v for k, v in (p.get("da_controllare") or {}).items() if not (conf and conf >= v["dal"])}
        for k in set(p.get("da_controllare") or {}) - set(dc):  # foglio nuovo controllato a mano: non va riproposto
            if k.startswith("edizione:") and k[9:] not in p.setdefault("edizioni_viste", []):
                p["edizioni_viste"].append(k[9:])
        if dc:
            p["da_controllare"] = dc
            add_stale(p, "Da controllare: " + "; ".join(v["msg"] for v in dc.values()))
        else:
            p.pop("da_controllare", None)
        # promozioni: data di fine dalla nota (o dal campo promo_fino); passata -> fuori da tabella e medie
        end = p.get("promo_fino") or promo_end(p.get("offer") or "")
        # proroga: nota scaduta ma una pagina della banca letta oggi riporta una data di fine successiva -> la nota
        # prende da sola la nuova data e la promozione resta. Altrimenti la promozione esce dalla tabella e la nota
        # dice "scaduta il …". In nessuno dei due casi la scadenza da sola mette il conto da verificare.
        if end and end < today:
            urls = {s["url"] for s in sources if p["id"] in s["products"]} | {p.get("source") or ""}
            nuova = min((d for u in urls if u in texts for d in [proroga(p.get("offer") or "", p.get("promo") or {}, texts[u], end, today)] if d),
                        default="")
            # con un tasso promozionale la proroga vale solo se oggi quel tasso è stato riletto al suo posto:
            # una data nuova con un tasso diverso (o di un altro prodotto) non è una semplice proroga
            riletti = (all((p["id"], "promo", c) in done for c in (p.get("promo") or {}))
                       and (p.get("promo") or {}) == promo0.get(p["id"], {}))
            if nuova and not riletti:
                add_stale(p, f"La promozione nella nota è scaduta il {dit(end)}; sulla pagina della banca c'è una data nuova, "
                             f"il {dit(nuova)}, ma il tasso promozionale non si ritrova uguale: promozione tolta dalla tabella, "
                             "controlla le nuove condizioni")
                nuova = ""
            if nuova:
                p["offer"] = proroga_nota(p.get("offer") or "", end, nuova)
                if p.get("promo_fino"):
                    p["promo_fino"] = nuova
                p["prorogata"] = {"da": end, "al": nuova, "il": today}
                print(f"Promozione prorogata: {p['bank']} dal {dit(end)} al {dit(nuova)} (letto dalla pagina della banca)")
                end = nuova
        if end and end < today:
            p["promo_scaduta"] = end  # build: promo fuori da tabella e medie; la pagina scrive "scaduta il …" nella nota
        else:
            p.pop("promo_scaduta", None)
        # conti non riletti da troppi giorni, qualunque sia il motivo (sito che blocca, simulatore fermo, fonte tolta)
        if p.get("kind") == "ufficiale":
            last = max(str(p.get("auto_checked") or ""), "")
            hand_ok = str(p.get("verified_on") or "")
            age = lambda d: (dt.date.fromisoformat(today) - dt.date.fromisoformat(d)).days if d else 10 ** 6
            whole = age(last) > OLD_AUTO and age(hand_ok) > OLD_HAND
            if whole:
                when = f"non riletti in automatico dal {dit(last)}" if last else "mai riletti in automatico"
                extra_v = f" (ultima verifica a mano il {dit(hand_ok)})" if hand_ok else ""
                add_stale(p, f"Tassi {when}{extra_v}: da ricontrollare sul sito della banca")
            # lo stesso per ogni singolo tasso: un conto riletto oggi può avere tassi che nessuna fonte ridà
            # (durata non più nella pagina, promozione presa dalla nota, tasso mai ancorato)
            letti = {k: v for k, v in (p.get("letti") or {}).items()
                     if (p.get(k.split(":")[0]) or {}).get(k.split(":")[1]) is not None}
            for f in ("rates", "promo"):
                for c in (p.get(f) or {}):
                    k = f"{f}:{c}"
                    if (p["id"], f, c) in done:
                        letti[k] = today
                    elif k not in letti and (p["id"], f, c) in anchored and last:
                        letti[k] = last  # prima volta: un tasso con un'ancora era letto all'ultimo controllo del conto
            p["letti"] = letti
            old_cells = {f"{f}:{c}": letti.get(f"{f}:{c}", "") for f in ("rates", "promo") for c in (p.get(f) or {})
                         if age(letti.get(f"{f}:{c}", "")) > OLD_AUTO and age(hand_ok) > OLD_HAND
                         and not (f == "promo" and p.get("promo_scaduta"))}
            if old_cells and not whole:
                p["celle_vecchie"] = old_cells
            else:
                p.pop("celle_vecchie", None)
    # conti aggiunti a mano: quello che si è riletto resta sul PC anche quando arriva un pacchetto nuovo
    local["manuali"] = {i: {k: P[i].get(k) for k in ("rates", "promo", "doc_date", "stale", "auto_checked", "source")}
                        for i in hand if i in P}
    rates["products"] = [p for p in rates["products"] if not (p.get("from_censire") and p["id"] not in hand and p["id"].startswith("man-"))]
    # banche nuove su ConfrontaConti: solo sul PC (da GitHub il sito risponde 403) o con --confrontaconti
    if getattr(sys, "frozen", False) or "--confrontaconti" in sys.argv:
        check_cc(rates, local, M, gone, today, problems)
    try:
        write_safe(LOCAL, json.dumps(local, ensure_ascii=False, indent=1))
    except OSError as e:
        problems.append(f"Non riesco a scrivere {LOCAL.name}: {e}")
    rates["auto_checked_on"] = today
    where = "PC Windows" if getattr(sys, "frozen", False) else ("GitHub" if os.environ.get("GITHUB_ACTIONS") else "manuale")
    rates["last_run"] = {"at": dt.datetime.now().strftime("%Y-%m-%dT%H:%M"), "where": where,
                         "changes": len(changes), "problems": len(problems)}
    if changes:
        rates["checked_on"] = today
    # fotografia di ogni giorno (l'ultimo giro della giornata sovrascrive): le Variazioni confrontano due date qualsiasi
    (DATA / "history").mkdir(exist_ok=True)
    write_safe(DATA / "history" / f"{today}.json", json.dumps(rates, ensure_ascii=False, indent=1))
    write_safe(DATA / "rates.json", json.dumps(rates, ensure_ascii=False, indent=1))
    write_safe(STATE, json.dumps(state, ensure_ascii=False, indent=1))
    rep = [f"# Controllo automatico del {today}", "", f"## Variazioni ({len(changes)})", *[f"- {c}" for c in changes],
           "", f"## Da verificare ({len(problems)})", *[f"- {c}" for c in problems],
           "", "## Fogli informativi con la data nel nome (edizioni nuove)", *[f"- {c}" for c in ediz_diag]]
    (DATA / "last_run.md").write_text("\n".join(rep) + "\n", encoding="utf-8")
    print("\n".join(rep))
    build(DATA, OUT, sources=base_sources, sources_info=src_info)
    log_run(f"OK - {len(changes)} variazioni, {len(problems)} da verificare, {len(texts)} fonti lette")
    # il programma del PC non prepara più testi per chat di IA (dal 29/12 deve essere del tutto indipendente).
    # Solo dal repository, a richiesta: python tools/scrape.py --settimanale
    if getattr(sys, "frozen", False):
        for f in (HERE / "controllo-settimanale.txt", DATA / "controllo-settimanale.txt"):
            f.unlink(missing_ok=True)
    elif "--settimanale" in sys.argv:
        from weekly import write_prompt  # solo nel repository: weekly.py non è dentro estrazione.exe
        n = write_prompt(DATA, rates, texts, sources, changes, problems, today)
        print(f"Preparato {DATA / 'controllo-settimanale.txt'} ({n} parti) per il controllo settimanale")


def conf_date(p: dict, M: dict) -> str:
    """Data della conferma a mano del conto (verifiche.js) che chiude i suoi avvisi, o "".
    Una conferma con tassi corretti a mano diversi da quelli dei dati NON chiude gli avvisi: il conto resta
    "da verificare" e la pagina continua a mostrare la correzione (etichetta "corretto a mano") finché la fonte
    non riporta gli stessi valori o qualcuno non conferma di nuovo senza modifiche."""
    m = M.get(p["id"]) or {}
    c = m.get("confirmed") or {}
    if not c.get("date"):
        return ""
    cur = {**(p.get("rates") or {})}
    for k, v in (m.get("rates") or {}).items():
        if isinstance(v, (int, float)) and (cur.get(k) is None or abs(cur[k] - v) > 1e-9):
            return ""
    return str(c["date"])[:10]


def write_safe(f: Path, txt: str) -> None:
    """Scrive su un file temporaneo e poi lo sostituisce: un'interruzione a metà non lascia un file rovinato."""
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_text(txt, encoding="utf-8")
    os.replace(tmp, f)


def load_rates() -> dict:
    """rates.json; se è rovinato riparte dall'ultima fotografia leggibile in data/history."""
    try:
        return json.loads((DATA / "rates.json").read_text(encoding="utf-8"))
    except ValueError:
        for f in sorted((DATA / "history").glob("*.json"), reverse=True):
            try:
                r = json.loads(f.read_text(encoding="utf-8"))
                print(f"ATTENZIONE: rates.json rovinato, riparto dalla fotografia del {f.stem}")
                return r
            except ValueError:
                continue
        raise


MESI = ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre", "ottobre", "novembre", "dicembre"]


def dit(d: str) -> str:
    return "/".join(reversed(str(d)[:10].split("-"))) if d else "?"


def fmt(v) -> str:
    return "?" if v is None else f"{v:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def lab(col: str) -> str:
    return {"av": "a vista", "33g": "33 giorni"}.get(col, col[:-1] + " mesi" if col.endswith("m") else col)


def add_stale(p: dict, msg: str) -> None:
    if not p.get("stale"):
        p["stale"] = msg
    elif msg not in p["stale"]:
        p["stale"] = p["stale"].rstrip(". ") + ". " + msg


DATA_RE = re.compile(r"(\d{1,2})\s*([/.])\s*(\d{1,2})\s*\2\s*(\d{4})|(\d{1,2})\s+(" + "|".join(MESI) + r")\s+(\d{4})", re.I)


def date_in(text: str):
    """Date scritte in un testo: 31/12/2026, 31.12.2026, 31 dicembre 2026 -> (posizione, AAAA-MM-GG)."""
    for m in DATA_RE.finditer(text):
        try:
            if m.group(1):
                d = dt.date(int(m.group(4)), int(m.group(3)), int(m.group(1)))
            else:
                d = dt.date(int(m.group(7)), MESI.index(m.group(6).lower()) + 1, int(m.group(5)))
        except ValueError:
            continue
        yield m.start(), d.isoformat()


def promo_end(offer: str) -> str:
    """Data di fine di una promozione scritta nella nota: la prima data che non segue "dal" ("fino al 31/12/2026",
    "entro il 12/01/2027", "dal 01/12/2026 al 30/06/2027" -> 30/06/2027, anche "31 dicembre 2026" o "31.12.2026");
    "(dicembre 2026)" -> fine mese. "" se non c'è."""
    for pos, d in date_in(offer):
        if not re.search(r"\bdal(?:l')?\s*$", offer[max(0, pos - 6):pos], re.I):
            return d
    m = re.search(r"\b(" + "|".join(MESI) + r")\s+(\d{4})\b", offer, re.I)
    if m:
        y, mo = int(m.group(2)), MESI.index(m.group(1).lower()) + 1
        return (dt.date(y + mo // 12, mo % 12 + 1, 1) - dt.timedelta(days=1)).isoformat()
    return ""


CHIAVI_PROROGA = re.compile(r"valid|prorog|iniziativ|promo|offert|fino al|entro|scaden|termin", re.I)
FINE_PROROGA = re.compile(r"valid|prorog|entro|fino|scaden|termin|sottoscri|apert|attiv", re.I)
NON_FINE = re.compile(r"interess|accredit|liquidat|liquidazion|pagament|rimbors|capitalizz|cedol|matur", re.I)
PAROLE_VUOTE = {"fino", "entro", "nuovi", "nuova", "clienti", "cliente", "conto", "deposito", "liquidità", "tasso",
                "tassi", "mesi", "anno", "della", "delle", "dello", "sulle", "somme", "apertura", "aperture", "promozione",
                "offerta", "valida", "valido", "accredito", "stipendio", "vincolo", "vincoli", "annuo", "lordo"}


def proroga(offer: str, promo: dict, text: str, end: str, today: str) -> str:
    """Nuova data di fine di una promozione scaduta, letta nella pagina della banca. Vale la prima data dopo oggi
    (entro 18 mesi) detta come fine di validità ("valida ... al", "fino al", "entro"; mai dopo "dal" né riferita a
    interessi, accrediti, liquidazioni, rimborsi) in una frase che, insieme a quella prima, nomina il prodotto della
    nota (una sua parola di almeno 5 lettere); solo se la nota non nomina nulla basta il tasso promozionale.
    Se la pagina riporta ancora la vecchia data come fine, nessuna proroga. "" se non c'è."""
    if not text:
        return ""
    parole = {w.lower() for w in re.findall(r"[A-Za-zÀ-ÿ]{5,}", offer)} - PAROLE_VUOTE
    tassi = {f"{v:.2f}".replace(".", ",") for v in (promo or {}).values() if isinstance(v, (int, float))}
    tassi |= {t.rstrip("0").rstrip(",") for t in tassi}
    limite = (dt.date.fromisoformat(today) + dt.timedelta(days=550)).isoformat()
    best, vecchia = "", False
    frasi = re.split(r"(?<=[.;!?])\s+(?=\D)|\n{2,}", text)
    for i, frase in enumerate(frasi):
        if not CHIAVI_PROROGA.search(frase):
            continue
        ctx = (frasi[i - 1] + " " if i else "") + frase  # il prodotto può essere nominato nella frase prima
        if parole:
            if not any(re.search(r"\b" + re.escape(w) + r"\b", ctx.lower()) for w in parole):
                continue
        elif not any(re.search(r"(?<![\d,])" + re.escape(t) + r"\s*%", ctx) for t in tassi):
            continue
        for pos, d in date_in(frase):
            prima = frase[max(0, pos - 60):pos]
            if re.search(r"\bdal(?:l')?\s*$", prima, re.I) or not FINE_PROROGA.search(prima) or NON_FINE.search(prima[-40:]):
                continue  # data d'inizio, data non detta come fine di validità, o data di interessi/accrediti
            if d == end:
                vecchia = True
            elif end < d and today <= d <= limite and (not best or d < best):
                best = d
    return "" if vecchia else best


def expired(p: dict, today: str) -> bool:
    """Promozione con la data di fine (nota o promo_fino) già passata: se sparisce dalla pagina non è un avviso."""
    end = p.get("promo_fino") or promo_end(p.get("offer") or "")
    return bool(end) and end < today


def proroga_nota(offer: str, end: str, nuova: str) -> str:
    """Nota con la data di fine sostituita da quella nuova (scritta come GG/MM/AAAA); se la data non c'è scritta
    per intero (es. "(dicembre 2026)") aggiunge "prorogata al …"."""
    for m in DATA_RE.finditer(offer):
        if next(date_in(m.group(0)), (0, ""))[1] == end:
            return offer[:m.start()] + dit(nuova) + offer[m.end():]
    return offer.rstrip(". ") + f" (prorogata al {dit(nuova)})"


def fkey(x: dict) -> str:
    return ",".join(x.get("products", [])) + "|" + x.get("type", "foglio informativo")


def merge_sources(base: list, obj: dict, lst: list) -> list:
    """Unisce sources.json (sempre il più aggiornato, arriva con ogni pacchetto) e le modifiche fatte a mano in fonti.js:
    le fonti cambiate o aggiunte a mano vincono, quelle tolte a mano restano tolte, tutto il resto viene da sources.json.
    fonti.js nuovo ha "manual" e "dropped"; in quello vecchio (solo "list") sono modifiche a mano solo gli indirizzi che
    non sono mai stati in sources.json (fonti_superate.json = indirizzi usati in passato)."""
    if isinstance(obj.get("manual"), list):
        manual = [x for x in obj["manual"] if isinstance(x, dict) and str(x.get("url", "")).startswith("http") and x.get("products")]
        for x in manual:
            x.setdefault("type", "foglio informativo")
            x.setdefault("bank", "")
        dropped = {str(k) for k in obj.get("dropped", [])}
    else:
        old = set()
        f = HERE / "fonti_superate.json"
        if f.exists():
            try:
                old = set(json.loads(f.read_text(encoding="utf-8")))
            except Exception:
                pass
        known = {b["url"] for b in base} | old
        manual = [x for x in lst if x["url"] not in known]
        dropped = set()
    mk = {fkey(x) for x in manual}
    return [dict(b) for b in base if fkey(b) not in mk and fkey(b) not in dropped] + manual


def places() -> list:
    """Cartelle dove cercare i file scritti dalla pagina: quella di rete in rete.txt (se c'è), poi quella dell'eseguibile."""
    out = [HERE]
    cfg = HERE / "rete.txt"
    if cfg.exists():
        for line in cfg.read_text(encoding="utf-8-sig").splitlines():
            if line.strip() and not line.strip().startswith("#"):
                out.insert(0, Path(line.strip().strip('"')))
                break
    return out


def read_js(f: Path) -> dict:
    t = f.read_text(encoding="utf-8-sig").strip()
    if not t.startswith("{"):
        t = t[t.index("=") + 1:]
    x = json.loads(t.strip().rstrip(";"))
    return x.get("dati", x) if isinstance(x, dict) else {}


def load_manual() -> dict:
    """Dati inseriti a mano dalla pagina (manuali.js vecchio, censire.js, verifiche.js), come li vede la pagina."""
    M = {}
    for name in ("manuali.js", "censire.js", "verifiche.js"):
        for d in places():
            f = d / name
            if not f.exists():
                continue
            try:
                M.update({k: v for k, v in read_js(f).items() if isinstance(v, dict)})
            except Exception as e:
                print(f"ATTENZIONE: {f} non è leggibile ({e})")
            break
    return M


def is_anchor(a) -> bool:
    """Ancore di testo di anchors.py ({campo: {colonna: {"ctx", "k", "j"}}}), non modelli di simgen/simulatori."""
    return isinstance(a, dict) and all(isinstance(cs, dict) and all(isinstance(x, dict) and "ctx" in x and "k" in x
                                       for x in cs.values()) for cs in a.values()) and any(a.values())


def nuova_edizione(s: dict, sources: list, prods: list, state: dict, changes: list, diag: list, today: str) -> dict:
    """Cerca un'edizione più recente (non futura) del foglio informativo s nelle pagine della stessa banca lette oggi
    (e nelle pagine "indice" della fonte). La prende solo se rilegge i tassi dello stesso conto.
    -> (fonte da usare, None) oppure (fonte di prima, (indirizzo nuovo, avviso)) se il foglio nuovo non si legge."""
    import fetchtext
    import urllib.parse as up
    # pagine della banca lette oggi: tutte quelle (pagine prodotto, simulatori, codice delle pagine) che stanno su un
    # dominio della banca, cioè su un dominio di una sua fonte o di un suo conto (esclusi i siti che ospitano file)
    dom = lambda u: ".".join(up.urlsplit(u).hostname.split(".")[-2:]) if u and up.urlsplit(u).hostname else ""
    host_file = {"website-files.com", "ctfassets.net", "cloudinary.com", "amazonaws.com", "googleapis.com"}
    mine = {dom(x["url"]) for x in sources if x["bank"] == s["bank"]} | {dom(p.get(k)) for p in prods for k in ("source", "fi_source")}
    sims = [x["url"] for x in SIMULATORS + GENERIC if x["bank"] == s["bank"]]  # pagine dei simulatori della banca
    mine |= {dom(u) for u in sims}
    mine -= host_file | {""}
    pages = [u for u in list(fetchtext._CACHE) if dom(u) in mine and doc_type(u) == "pagina"]
    pages += [u for u in sims + (s.get("indice") or []) if u not in pages]
    links, lette = set(), 0
    for u in pages:
        r = fetchtext._CACHE.get(u)
        if r is None and u in sims + (s.get("indice") or []):
            try:
                fetch_raw(u, tries=1)
            except Exception:
                pass
            r = fetchtext._CACHE.get(u)
        if r is None or isinstance(r, Exception) or r.content[:5] == b"%PDF-":
            continue
        lette += 1
        links |= edizioni.link_pdf(r.text, u)
    nome = edizioni.nome_file(s["url"])
    if not lette:
        diag.append(f"{s['bank']}: {nome} – nessuna pagina della banca letta oggi in cui cercare il link")
        return s, None
    presente = any(edizioni.base(u) == edizioni.base(s["url"]) and edizioni.edizione(u) == edizioni.edizione(s["url"])
                   for u in links)  # stessa edizione, anche con un codice diverso davanti al nome
    cand = edizioni.piu_recente(s["url"], links, today)
    if not cand:
        diag.append(f"{s['bank']}: {nome} – " + ("link presente nella pagina, nessuna edizione più recente" if presente
                                                 else "link non presente nelle pagine lette: edizioni nuove non rilevabili"))
        return s, None
    try:
        text = fetch_text(cand)
    except Exception as e:
        diag.append(f"{s['bank']}: edizione nuova {edizioni.nome_file(cand)} non scaricabile ({str(e)[:60]})")
        return s, (cand, f"la banca ha pubblicato un foglio informativo più recente ({cand}) che oggi non si scarica: "
                         "i tassi vengono ancora dal foglio di prima; controllali sul foglio nuovo, poi conferma")
    old = ((state.get(s["url"]) or {}).get("anchors") or {})
    nuove = calibrate(text, prods)[0]  # con i tassi noti, o con le ancore del foglio di prima (tasso cambiato)
    ok = any(nuove.get(p["id"]) for p in prods) or any(apply(text, {p["id"]: old[p["id"]]})[0].get(p["id"])
                                                         for p in prods if p["id"] in old and is_anchor(old[p["id"]]))
    if not ok:
        diag.append(f"{s['bank']}: edizione nuova {edizioni.nome_file(cand)} trovata ma non rilegge i tassi del conto: tenuta quella di prima")
        return s, (cand, f"la banca ha pubblicato un foglio informativo più recente ({cand}) in cui il programma non "
                         "ritrova i tassi: i tassi vengono ancora dal foglio di prima; controllali sul foglio nuovo, poi conferma")
    state.setdefault("edizioni", {})[s["url"]] = cand
    changes.append(f"{s['bank']}: foglio informativo nuovo {edizioni.nome_file(cand)} (prima {nome})")
    diag.append(f"{s['bank']}: passato all'edizione nuova {edizioni.nome_file(cand)}")
    return {**s, "url": cand}, None


def doc_type(url: str) -> str:
    return "foglio informativo" if re.search(r"pdf", url, re.I) else "pagina"


def add_hand(rates: dict, P: dict, M: dict, local: dict, gone: set, sources: list, today: str, problems: list) -> tuple:
    """Conti della scheda Da censire con un link: entrano nell'estrazione. Un conto nuovo (id man-...) parte dai tassi
    riletti l'ultima volta su questo PC (stato_pc.json) o, la prima volta, da quelli inseriti a mano: servono a trovare
    dove stanno i tassi nella pagina. Restituisce (id letti, fonti da aggiungere)."""
    cache = local.get("manuali") or {}
    hand, extra = [], []
    for pid, m in M.items():
        url = str(m.get("source") or "").strip()
        if pid in gone or not re.match(r"https?://\S+$", url):
            continue
        r0 = {k: v for k, v in (m.get("rates") or {}).items() if isinstance(v, (int, float))}
        p = P.get(pid)
        c = cache.get(pid) or {}
        if p is None:
            if not m.get("bank"):
                continue
            p = {"id": pid, "bank": m["bank"], "product": m.get("product") or "", "rates": dict(c.get("rates") or r0),
                 "promo": dict(c.get("promo") or {}), "kind": "ufficiale", "source": url,
                 "doc_date": c.get("doc_date") or m.get("date") or today, "on_cc": False, "initial": False}
            if c.get("stale"):
                p["stale"] = c["stale"]
            if c.get("auto_checked"):
                p["auto_checked"] = c["auto_checked"]
            if c.get("source") and c["source"] != url:  # link cambiato: si riparte dai tassi inseriti a mano
                p["rates"], p["promo"] = dict(r0 or p["rates"]), {}
            rates["products"].append(p)
            P[pid] = p
        elif p.get("kind") == "ufficiale" and not p.get("from_censire"):
            continue  # conto già letto in automatico: le correzioni a mano si fanno in Da verificare
        else:
            p["rates"] = p.get("rates") or r0
            p["kind"] = "ufficiale"
        p["from_censire"] = True
        p["source"] = url
        p["notes"] = "Conto completato a mano (" + (m.get("by") or "?") + "): i tassi si rileggono ogni giorno dal link inserito."
        if not p["rates"]:
            problems.append(f"{p['bank']} – {p['product']}: per rileggerlo dal link serve almeno un tasso inserito a mano in Da censire")
            continue
        hand.append(pid)
        if not any(s["url"] == url and pid in s["products"] for s in sources):
            extra.append({"url": url, "bank": p["bank"], "products": [pid], "type": doc_type(url), "hand": True})
    return hand, extra


def cc_links(html_text: str) -> dict:
    """Banche nell'elenco di ConfrontaConti: {slug: nome} dai link /banche-conti/<slug>.aspx."""
    out = {}
    for slug, name in re.findall(r"""href=["'](?:https?://www\.confrontaconti\.it)?/?banche-conti/([a-z0-9-]+)\.aspx["'][^>]*>(.*?)</a>""",
                                 html_text, re.I | re.S):
        slug = slug.lower()
        name = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", name)).strip()
        name = name.replace("&amp;", "&").replace("&#39;", "'")
        if slug.startswith("banche-confrontate") or (slug in out and out[slug]):
            continue
        out[slug] = name
    return out


def norm_bank(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFD", s.lower())
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"\(.*?\)|\b(banca|banco|bank|spa|s\.p\.a\.|gruppo|bancario|italia|con)\b", " ", s)
    return re.sub(r"[^a-z0-9]+", "", s)


def check_cc(rates: dict, local: dict, M: dict, gone: set, today: str, problems: list) -> None:
    """Elenco delle banche di ConfrontaConti: quelle mai viste finiscono in "Da completare" nella pagina.
    Prima prova il sito; ConfrontaConti però blocca spesso i programmi (pagina di controllo anti-robot, che non si
    aggira): allora usa una copia della pagina salvata dal browser (Ctrl+S) nella cartella del programma."""
    page, how = None, ""
    try:
        t = fetch_raw(CC_URL, tries=1)
        if len(cc_links(t)) >= 10:
            page, how = t, "dal sito"
    except Exception as e:
        print(f"ConfrontaConti: il sito non risponde al programma ({str(e)[:80]})")
    if page is None:
        best = None
        for d in places():
            for f in list(d.glob("*.htm")) + list(d.glob("*.html")):
                if f.name.lower() in ("confronta_conti.html", "index.html") or f.stat().st_size > 8_000_000:
                    continue
                try:
                    t = f.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                if len(cc_links(t)) >= 10 and (best is None or f.stat().st_mtime > best[0]):
                    best = (f.stat().st_mtime, t, f.name)
        if best:
            page = best[1]
            how = f"dalla copia salvata {best[2]} del {dt.date.fromtimestamp(best[0]):%d/%m/%Y}"
            local["cc_copy_date"] = dt.date.fromtimestamp(best[0]).isoformat()
    prev = rates.get("cc_check") or local.get("cc_check") or {}
    if page is None:
        rates["da_completare"] = [x for x in local.get("da_completare", []) if x["id"] not in gone]
        rates["cc_check"] = {"on": today, "ok": False, "last_ok": prev.get("last_ok"), "how": prev.get("how", "")}
        local["cc_check"] = rates["cc_check"]
        problems.append("ConfrontaConti: elenco delle banche non letto (il sito blocca i programmi e nella cartella non c'è "
                        "una copia della pagina salvata dal browser)")
        return
    links = cc_links(page)
    uni = rates.setdefault("universe", {})
    known = uni.get("cc_slugs") or {}
    banks = [p["bank"] for p in rates["products"]] + [m.get("bank", "") for m in M.values() if isinstance(m, dict)]
    banks += [x.get("bank", "") for x in rates.get("excluded", []) if isinstance(x, dict)]
    banks += uni.get("excluded", []) + uni.get("confrontaconti", [])
    nb = {norm_bank(b) for b in banks if b and len(norm_bank(b)) >= 3}
    seen = local.setdefault("cc_first_seen", {})
    new = []
    for slug, name in links.items():
        if slug in known or "cc:" + slug in gone:
            continue
        n = norm_bank(name or slug.replace("-", " "))
        if n and any(n == b or (len(n) >= 4 and n in b) or (len(b) >= 4 and b in n) for b in nb):
            continue  # già in tabella (anche se aggiunta a mano con un nome un po' diverso)
        new.append({"id": "cc:" + slug, "slug": slug, "name": name or slug, "first_seen": seen.setdefault(slug, today),
                    "url": f"https://www.confrontaconti.it/banche-conti/{slug}.aspx"})
    left = [known[s] for s in known if s not in links]
    rates["da_completare"] = new
    rates["cc_check"] = {"on": today, "ok": True, "last_ok": today, "how": how, "n": len(links), "left": left}
    local["da_completare"], local["cc_check"] = new, rates["cc_check"]
    if new:
        problems.append("ConfrontaConti: banche nuove da completare: " + ", ".join(x["name"] for x in new))
    if left:
        problems.append("ConfrontaConti: non sono più nell'elenco (restano seguite dal loro sito): " + ", ".join(left))


def load_overrides(sources: list) -> tuple:
    """Fonti modificate dalla scheda "Fonti" della pagina: file fonti.js accanto all'eseguibile oppure
    nella cartella di rete scritta nella prima riga di rete.txt. Se il file manca o non è valido si usa sources.json."""
    places = [HERE]
    cfg = HERE / "rete.txt"
    if cfg.exists():
        for line in cfg.read_text(encoding="utf-8-sig").splitlines():
            if line.strip() and not line.strip().startswith("#"):
                places.insert(0, Path(line.strip().strip('"')))
                break
    for d in places:
        f = d / "fonti.js"
        try:
            t = f.read_text(encoding="utf-8-sig").strip()
        except OSError:
            continue
        try:
            if not t.startswith("{"):
                t = t[t.index("=") + 1:]
            obj = json.loads(t.rstrip().rstrip(";"))
            lst = [x for x in obj.get("list", []) if isinstance(x, dict) and str(x.get("url", "")).startswith("http") and x.get("products")]
            if not lst:
                raise ValueError("elenco vuoto")
        except Exception as e:  # file rovinato: meglio le fonti originali che nessuna fonte
            print(f"ATTENZIONE: {f} non è leggibile ({e}), uso sources.json")
            continue
        for x in lst:
            x.setdefault("type", "foglio informativo")
            x.setdefault("bank", "")
        lst = merge_sources(sources, obj, lst)
        # pagine prima dei fogli informativi, come in sources.json
        lst.sort(key=lambda x: 0 if x["type"] == "pagina" else 1)
        exp = obj.get("expect") if isinstance(obj.get("expect"), dict) else {}
        rem = [x for x in obj.get("removed", []) if isinstance(x, dict) and x.get("id")]
        return lst, {"file": str(f), "by": obj.get("by"), "date": obj.get("date"), "n": len(lst), "expect": exp, "removed": rem}
    return sources, None


def log_run(esito: str) -> None:
    """Una riga per ogni esecuzione in data/esecuzioni.log (prova che l'estrazione gira davvero)."""
    line = f"{dt.datetime.now():%d/%m/%Y %H:%M:%S}  {esito}"
    print("ESITO:", line)
    try:
        with open(DATA / "esecuzioni.log", "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # anche un errore lascia traccia nel log
        log_run(f"ERRORE - {type(e).__name__}: {str(e)[:200]}")
        raise
