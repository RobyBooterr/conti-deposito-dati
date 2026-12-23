#!/usr/bin/env python3
"""Controllo automatico giornaliero, senza IA.

Per ogni fonte di sources.json: scarica il documento, rilegge i tassi con le ancore
(tools/anchors.py), aggiorna data/rates.json e rigenera data.json.
Regole di prudenza:
- un tasso che cambia di più di MAX_JUMP punti, o fuori 0-10%, non viene accettato;
- se un dato non si riesce a rileggere il prodotto resta col valore dell'ultima verifica
  e viene marcato "da verificare" (campo stale), così l'app lo segnala;
- dopo ogni giro le ancore vengono ricalcolate sul documento nuovo.
Scrive data/last_run.md e, a ogni giro, la fotografia del giorno in data/history/ (serve al confronto tra date).
"""
import datetime as dt
import hashlib
import os
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from build import build  # noqa: E402
try:  # usa i certificati di Windows/macOS (proxy aziendali con ispezione SSL)
    import truststore
    truststore.inject_into_ssl()
except ImportError:
    pass
from anchors import apply, calibrate  # noqa: E402
from fetchtext import fetch_raw, fetch_text  # noqa: E402
from simulators import SIMULATORS  # noqa: E402
from weekly import write_prompt  # noqa: E402

if getattr(sys, "frozen", False):  # versione .exe per Windows: tutto accanto all'eseguibile
    HERE = Path(sys.executable).resolve().parent
    OUT = HERE / "data.json"
else:
    OUT = HERE.parent / "data.json"
DATA = HERE.parent / "data" if not getattr(sys, "frozen", False) else HERE / "data"
STATE = DATA / "scrape_state.json"
MAX_JUMP = 1.5


def main() -> None:
    for stream in (sys.stdout, sys.stderr):  # su Windows la console non è UTF-8
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    today = dt.date.today().isoformat()
    rates = json.loads((DATA / "rates.json").read_text(encoding="utf-8"))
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
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    texts = {}
    P = {p["id"]: p for p in rates["products"]}
    changes, problems = [], []

    def accept(p, field, col, new, where):
        """Applica un tasso letto. -> "uguale", "cambiato" o "" (rifiutato perché anomalo)."""
        old = (p.get(field) or {}).get(col)
        if old is not None and abs(new - old) < 1e-9:
            return "uguale"
        if not (0 <= new <= 10) or (old is not None and abs(new - old) > MAX_JUMP):
            problems.append(f"{p['bank']} – {p['product']} {col}: letto {new} (prima {old}) da {where}, non accettato")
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

    # 2) pagine dei prodotti sul sito, poi fogli informativi (sources.json è già in quest'ordine):
    #    un prodotto letto per intero da una fonte non viene riletto dalle successive

    for s in sources:
        prods = [P[i] for i in s["products"] if i in P and P[i].get("kind") == "ufficiale" and i not in covered]
        if not prods:
            continue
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
        if sha != st.get("sha"):
            vals, _ = apply(text, prev)
            for p in prods:
                for field in ("rates", "promo"):
                    for col, new in vals.get(p["id"], {}).get(field, {}).items():
                        if (p["id"], field, col) in done:
                            continue
                        if accept(p, field, col, new, s.get("type", "foglio informativo")) == "cambiato":
                            p["doc_date"] = today
        # ricalcola le ancore sul documento di oggi; un dato che non si ritrova più è "da verificare"
        new, missing = calibrate(text, prods)
        incomplete = {m.split(".")[0] for m in missing}
        done |= {(pid, f, c) for pid, fs in new.items() for f, cs in fs.items() for c in cs}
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
            p["auto_checked"] = today
            lost = [(f, c) for f, cols in prev.get(p["id"], {}).items() for c in cols
                    if c not in new.get(p["id"], {}).get(f, {})]
            for f, c in lost:  # tiene la vecchia ancora: se la banca torna al formato di prima si riaggancia
                new.setdefault(p["id"], {}).setdefault(f, {})[c] = prev[p["id"]][f][c]
            if lost:
                p["stale"] = f"Il {today} il controllo automatico non ha ritrovato: " + ", ".join(c for _, c in lost)
                problems.append(f"{p['bank']} – {p['product']}: non ritrovato " + ", ".join(c for _, c in lost))
            else:
                p.pop("stale", None)
        state[s["url"]] = {"sha": sha, "anchors": new, "checked": today}

    rates["auto_checked_on"] = today
    where = "PC Windows" if getattr(sys, "frozen", False) else ("GitHub" if os.environ.get("GITHUB_ACTIONS") else "manuale")
    rates["last_run"] = {"at": dt.datetime.now().strftime("%Y-%m-%dT%H:%M"), "where": where,
                         "changes": len(changes), "problems": len(problems)}
    if changes:
        rates["checked_on"] = today
    # fotografia di ogni giorno (l'ultimo giro della giornata sovrascrive): le Variazioni confrontano due date qualsiasi
    (DATA / "history").mkdir(exist_ok=True)
    (DATA / "history" / f"{today}.json").write_text(json.dumps(rates, ensure_ascii=False, indent=1), encoding="utf-8")
    (DATA / "rates.json").write_text(json.dumps(rates, ensure_ascii=False, indent=1), encoding="utf-8")
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    rep = [f"# Controllo automatico del {today}", "", f"## Variazioni ({len(changes)})", *[f"- {c}" for c in changes],
           "", f"## Da verificare ({len(problems)})", *[f"- {c}" for c in problems]]
    (DATA / "last_run.md").write_text("\n".join(rep) + "\n", encoding="utf-8")
    print("\n".join(rep))
    build(DATA, OUT, sources=base_sources, sources_info=src_info)
    log_run(f"OK - {len(changes)} variazioni, {len(problems)} da verificare, {len(texts)} fonti lette")
    # il lunedì (o con --settimanale) prepara il testo per il controllo con una chat di IA
    if dt.date.today().weekday() == 0 or "--settimanale" in sys.argv:
        base = HERE if getattr(sys, "frozen", False) else DATA
        n = write_prompt(base, rates, texts, sources, changes, problems, today)
        print(f"Preparato {base / 'controllo-settimanale.txt'} ({n} parti) per il controllo settimanale")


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
