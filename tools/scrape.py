#!/usr/bin/env python3
"""Controllo automatico giornaliero, senza IA.

Per ogni fonte di sources.json: scarica il documento, rilegge i tassi con le ancore
(tools/anchors.py), aggiorna data/rates.json e rigenera data.json.
Regole di prudenza:
- un tasso che cambia di più di MAX_JUMP punti, o fuori 0-10%, non viene accettato;
- se un dato non si riesce a rileggere il prodotto resta col valore dell'ultima verifica
  e viene marcato "da verificare" (campo stale), così l'app lo segnala;
- dopo ogni giro le ancore vengono ricalcolate sul documento nuovo.
Scrive data/last_run.md e, se qualcosa è cambiato, una fotografia in data/history/.
"""
import datetime as dt
import hashlib
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from anchors import apply, calibrate  # noqa: E402
from fetchtext import fetch_text  # noqa: E402

DATA = HERE.parent / "data"
STATE = DATA / "scrape_state.json"
MAX_JUMP = 1.5


def main() -> None:
    today = dt.date.today().isoformat()
    rates = json.loads((DATA / "rates.json").read_text(encoding="utf-8"))
    sources = json.loads((HERE / "sources.json").read_text(encoding="utf-8"))
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    P = {p["id"]: p for p in rates["products"]}
    changes, problems = [], []

    for s in sources:
        prods = [P[i] for i in s["products"] if i in P and P[i].get("kind") == "ufficiale"]
        if not prods:
            continue
        try:
            text = fetch_text(s["url"])
        except Exception as e:  # sito irraggiungibile: tutto resta com'è
            if s["url"] in state:  # prima funzionava: lo segnalo nell'app
                for p in prods:
                    p["stale"] = f"Fonte non raggiungibile il {today}"
            problems.append(f"{s['bank']}: fonte non raggiungibile ({str(e)[:80]})")
            continue
        st = state.get(s["url"], {})
        sha = hashlib.sha256(text.encode()).hexdigest()
        prev = st.get("anchors") or calibrate(text, prods)[0]
        if sha != st.get("sha"):
            vals, _ = apply(text, prev)
            for p in prods:
                for field in ("rates", "promo"):
                    for col, new in vals.get(p["id"], {}).get(field, {}).items():
                        old = (p.get(field) or {}).get(col)
                        if old is not None and abs(new - old) < 1e-9:
                            continue
                        if not (0 <= new <= 10) or (old is not None and abs(new - old) > MAX_JUMP):
                            problems.append(f"{p['bank']} – {p['product']} {col}: letto {new} (prima {old}), non accettato")
                            continue
                        p.setdefault(field, {})[col] = new
                        p["doc_date"] = today
                        changes.append(f"{p['bank']} – {p['product']} {col}: {old} → {new}")
        # ricalcola le ancore sul documento di oggi; un dato che non si ritrova più è "da verificare"
        new, _ = calibrate(text, prods)
        for p in prods:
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
    if changes:
        rates["checked_on"] = today
        (DATA / "history").mkdir(exist_ok=True)
        (DATA / "history" / f"{today}.json").write_text(json.dumps(rates, ensure_ascii=False, indent=1), encoding="utf-8")
    (DATA / "rates.json").write_text(json.dumps(rates, ensure_ascii=False, indent=1), encoding="utf-8")
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    rep = [f"# Controllo automatico del {today}", "", f"## Variazioni ({len(changes)})", *[f"- {c}" for c in changes],
           "", f"## Da verificare ({len(problems)})", *[f"- {c}" for c in problems]]
    (DATA / "last_run.md").write_text("\n".join(rep) + "\n", encoding="utf-8")
    print("\n".join(rep))
    subprocess.run([sys.executable, str(HERE / "build.py")], check=True)


if __name__ == "__main__":
    main()
