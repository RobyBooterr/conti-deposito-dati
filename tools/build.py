#!/usr/bin/env python3
"""Genera data.json (letto dal pulsante Aggiorna dell'app) dai dati raccolti.

Uso:
    python3 build.py                      # legge ../data/rates.json (+ ../data/manual.json se esiste)
    python3 build.py --out ../data.json

manual.json (opzionale) ha la stessa forma di rates.json["products"]:
una lista di prodotti. Un prodotto con lo stesso "id" sostituisce quello
raccolto automaticamente; uno nuovo viene aggiunto. Serve per le banche che
non si riescono a leggere in automatico o per correggere un dato.
"""
import argparse
import json
from pathlib import Path

from anchors import LABELS

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "data"


def load(rates_path: Path, manual_path: Path) -> dict:
    data = json.loads(rates_path.read_text(encoding="utf-8"))
    if manual_path.exists():
        manual = json.loads(manual_path.read_text(encoding="utf-8"))
        by_id = {p["id"]: i for i, p in enumerate(data["products"])}
        for p in manual:
            p = {**p, "kind": p.get("kind", "manuale")}
            if p["id"] in by_id:
                data["products"][by_id[p["id"]]] = p
            else:
                data["products"].append(p)
    return data


def version(where: Path) -> str:
    """Versione del pacchetto: file VERSIONE accanto a data.json/estrazione.exe (lo scrive make_kit.py)."""
    for d in (where, HERE):
        f = d / "VERSIONE"
        if f.exists():
            return f.read_text(encoding="utf-8").strip()
    return ""


def build(data_dir: Path, out: Path, sources: list = None, sources_info: dict = None) -> None:
    """Scrive data.json (per l'app) e data.js (per la pagina aperta da una cartella, anche senza server)."""
    data = load(data_dir / "rates.json", data_dir / "manual.json")
    # conti eliminati: "excluded" in rates.json (per tutti) e "removed" in fonti.js (scheda Fonti del pacchetto Windows)
    gone = {x["id"] for x in data.get("excluded", []) if isinstance(x, dict) and x.get("id")}
    if sources_info:
        gone |= {x["id"] for x in sources_info.get("removed", []) if isinstance(x, dict) and x.get("id")}
    data["products"] = [p for p in data["products"] if p["id"] not in gone]
    # promozione scaduta (scrape.py, campo promo_scaduta): fuori da tabella, medie ed Excel; resta visibile solo nella nota
    for p in data["products"]:
        p.pop("stale_base", None)
        if p.get("promo_scaduta") and p.get("promo"):
            p["promo_old"] = p.pop("promo")
    if sources is None:  # elenco originale delle fonti, mostrato nella scheda "Fonti"
        for f in (HERE / "sources.json", out.parent / "sources.json"):
            if f.exists():
                sources = json.loads(f.read_text(encoding="utf-8"))
                break
    if sources:
        data["sources"] = sources
    for f in (HERE / "fonti_superate.json", out.parent / "fonti_superate.json"):
        if f.exists():
            data["sources_superate"] = json.loads(f.read_text(encoding="utf-8"))
            break
    if sources_info:
        data["sources_info"] = {k: v for k, v in sources_info.items() if k != "expect"}
    # una fotografia al giorno in data/history; nella pagina vanno solo quelle diverse dalla precedente
    # (un giorno senza fotografia propria vale come l'ultima fotografia precedente), più l'elenco di tutti i giorni
    hist, days, prev = {}, [], None
    for f in sorted((data_dir / "history").glob("*.json")):
        try:
            h = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:  # fotografia rovinata: si salta
            print(f"ATTENZIONE: fotografia {f.name} illeggibile, saltata")
            continue
        snap = [{**{k: x[k] for k in ("id", "bank", "product", "rates", "promo", "offer") if k in x and not (k == "promo" and x.get("promo_scaduta"))},
                 **({"dv": 1} if x.get("stale") or x.get("verify") else {})} for x in h["products"] if x["id"] not in gone]
        days.append(f.stem)
        if snap != prev:
            hist[f.stem] = snap
            prev = snap
    data["history"] = hist
    # app Android: per i conti "da verificare" le ancore delle loro fonti, così il telefono prova a rileggerli da sé
    st_f = data_dir / "scrape_state.json"
    state = json.loads(st_f.read_text(encoding="utf-8")) if st_f.exists() else {}
    stale = {p["id"] for p in data["products"] if p.get("stale")}
    ph = []
    for s in (sources or []):
        ids = [i for i in s.get("products", []) if i in stale]
        anc = (state.get(s["url"]) or {}).get("anchors") or {}
        # solo le durate che l'app già conosce (una durata nuova si rilegge dal PC o da GitHub)
        anc = {i: {f: {c: x for c, x in cs.items() if c in LABELS} for f, cs in anc[i].items()} for i in ids if anc.get(i)}
        anc = {i: fs for i, fs in anc.items() if any(fs.values())}
        if anc:
            ph.append({"url": s["url"], "bank": s.get("bank", ""), "type": s.get("type", ""), "anchors": anc})
    data["phone_anchors"] = ph
    data["history_days"] = days
    logos = data_dir / "logos.json"
    if logos.exists():
        data["logos"] = json.loads(logos.read_text(encoding="utf-8"))
    data["version"] = version(out.parent)
    txt = json.dumps(data, ensure_ascii=False)
    for f, t in ((out, txt), (out.with_name("data.js"), "window.CONTI_DATA=" + txt.replace("</", "<\\/") + ";\n")):
        tmp = f.with_name(f.name + ".tmp")  # file temporaneo e poi sostituzione: mai un data.js a metà
        tmp.write_text(t, encoding="utf-8")
        tmp.replace(f)
    print(f"Scritto {out} con {len(data['products'])} prodotti")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(DATA))
    ap.add_argument("--out", default=str(HERE.parent / "data.json"))
    a = ap.parse_args()
    build(Path(a.data), Path(a.out))


if __name__ == "__main__":
    main()
