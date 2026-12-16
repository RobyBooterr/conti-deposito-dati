"""Lettura dei tassi dai simulatori sui siti delle banche (prima fonte, quando c'è).

Ogni lettore riceve l'HTML grezzo della pagina e restituisce
{id_prodotto: {"rates": {colonna: tasso}, "promo": {...}}}.
Se la pagina cambia struttura il lettore non trova nulla e si ripiega sul foglio informativo.
"""
import re

# durata in mesi -> colonna della tabella
MONTHS = {1: "33g", 3: "3m", 6: "6m", 9: "9m", 12: "12m", 18: "18m", 24: "24m", 36: "36m", 48: "48m", 60: "60m"}


def _attrs(tag):
    return dict(re.findall(r'([\w-]+)="([^"]*)"', tag))


def illimity(html):
    """Pulsanti del simulatore: data-deposit-duration + data-deposit-rate-{premium,classic,unlocked-*}."""
    out = {}
    keys = {"premium": "illimity-prem-ns", "classic": "illimity-cl-ns",
            "unlocked-premium": "illimity-prem-sv", "unlocked-classic": "illimity-cl-sv"}
    seen = set()
    for tag in re.findall(r"<button[^>]*data-deposit-duration=[^>]*>", html):
        a = _attrs(tag)
        col = MONTHS.get(int(a["data-deposit-duration"]))
        if not col or col in seen:  # la pagina ripete il simulatore: basta il primo
            continue
        seen.add(col)
        for k, pid in keys.items():
            v = a.get(f"data-deposit-rate-{k}")
            if v:
                out.setdefault(pid, {}).setdefault("rates", {})[col] = float(v)
    return out


def ifis_rendimax(html):
    """JSON incorporato: data-rendimax-rates>{"vincolato":{"posticipato":{"6":2.75,...}},...}</script>"""
    import json
    m = re.search(r"data-rendimax-rates[^>]*>(\{.*?\})</script>", html, re.S)
    if not m:
        return {}
    d = json.loads(m.group(1))
    r2 = lambda x: round(float(x), 2)
    out = {}
    for pid, tab in (("ifis-post", d.get("vincolato", {}).get("posticipato")),
                     ("ifis-ant", d.get("vincolato", {}).get("anticipato")),
                     ("ifis-sv", d.get("svincolabile", {}).get("posticipato"))):
        if tab:
            out[pid] = {"rates": {MONTHS[int(k)]: r2(v) for k, v in tab.items() if int(k) in MONTHS}}
            if d.get("libero") is not None and pid != "ifis-sv":
                out[pid]["rates"]["av"] = r2(d["libero"])
    if d.get("like") is not None:
        out["ifis-like"] = {"rates": {"33g": r2(d["like"])}}
    return out


# url della pagina -> lettore
SIMULATORS = [
    {"bank": "illimity", "url": "https://www.illimity.bancaifis.it/conto-deposito/", "read": illimity},
    {"bank": "Banca Ifis", "url": "https://www.illimity.bancaifis.it/conto-deposito-rendimax/", "read": ifis_rendimax},
]
