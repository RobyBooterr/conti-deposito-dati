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
import re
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
from anchors import apply, calibrate, new_durations, sort_cols  # noqa: E402
from fetchtext import fetch_raw, fetch_text  # noqa: E402
from simulators import GENERIC, SIMULATORS  # noqa: E402
import simgen  # noqa: E402
from weekly import write_prompt  # noqa: E402

if getattr(sys, "frozen", False):  # versione .exe per Windows: tutto accanto all'eseguibile
    HERE = Path(sys.executable).resolve().parent
    OUT = HERE / "data.json"
else:
    OUT = HERE.parent / "data.json"
DATA = HERE.parent / "data" if not getattr(sys, "frozen", False) else HERE / "data"
STATE = DATA / "scrape_state.json"
MAX_JUMP = 1.5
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

    # 1 bis) simulatori generici: il programma impara da solo dove stanno i tassi nel codice della pagina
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
        conf = ((M.get(p["id"]) or {}).get("confirmed") or {})
        if conf.get("date") and str(conf["date"])[:10] >= max(nd.values()):
            p.pop("nuove_durate")
            continue
        val = {**(p.get("rates") or {}), **(p.get("promo") or {})}
        dd = "/".join(reversed(min(nd.values()).split("-")))
        msg = ("Durata nuova letta in automatico (" + ", ".join(f"{c[:-1]} mesi {str(val.get(c)).replace('.', ',')}%" for c in nd)
               + ", dal " + dd + "): controlla sul sito della banca e conferma")
        p["stale"] = (p["stale"] + ". " + msg) if p.get("stale") and msg not in p["stale"] else msg
    # conti aggiunti a mano: quello che si è riletto resta sul PC anche quando arriva un pacchetto nuovo
    local["manuali"] = {i: {k: P[i].get(k) for k in ("rates", "promo", "doc_date", "stale", "auto_checked", "source")}
                        for i in hand if i in P}
    rates["products"] = [p for p in rates["products"] if not (p.get("from_censire") and p["id"] not in hand and p["id"].startswith("man-"))]
    # banche nuove su ConfrontaConti: solo sul PC (da GitHub il sito risponde 403) o con --confrontaconti
    if getattr(sys, "frozen", False) or "--confrontaconti" in sys.argv:
        check_cc(rates, local, M, gone, today, problems)
    try:
        LOCAL.write_text(json.dumps(local, ensure_ascii=False, indent=1), encoding="utf-8")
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
    (DATA / "history" / f"{today}.json").write_text(json.dumps(rates, ensure_ascii=False, indent=1), encoding="utf-8")
    (DATA / "rates.json").write_text(json.dumps(rates, ensure_ascii=False, indent=1), encoding="utf-8")
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    rep = [f"# Controllo automatico del {today}", "", f"## Variazioni ({len(changes)})", *[f"- {c}" for c in changes],
           "", f"## Da verificare ({len(problems)})", *[f"- {c}" for c in problems]]
    (DATA / "last_run.md").write_text("\n".join(rep) + "\n", encoding="utf-8")
    print("\n".join(rep))
    build(DATA, OUT, sources=base_sources, sources_info=src_info)
    log_run(f"OK - {len(changes)} variazioni, {len(problems)} da verificare, {len(texts)} fonti lette")
    # il programma del PC non prepara più testi per chat di IA (Roby 29/12: deve essere del tutto indipendente).
    # Solo dal repository, a richiesta: python tools/scrape.py --settimanale
    if getattr(sys, "frozen", False):
        for f in (HERE / "controllo-settimanale.txt", DATA / "controllo-settimanale.txt"):
            f.unlink(missing_ok=True)
    elif "--settimanale" in sys.argv:
        n = write_prompt(DATA, rates, texts, sources, changes, problems, today)
        print(f"Preparato {DATA / 'controllo-settimanale.txt'} ({n} parti) per il controllo settimanale")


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
