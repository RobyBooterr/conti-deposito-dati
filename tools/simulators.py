"""Lettura dei tassi dai simulatori sui siti delle banche (prima fonte, quando c'è).

Ogni lettore riceve l'HTML grezzo della pagina e restituisce
{id_prodotto: {"rates": {colonna: tasso}, "promo": {...}}}.
Se la pagina cambia struttura il lettore non trova nulla e si ripiega sul foglio informativo.
"""
import re

# durata in mesi -> colonna della tabella
# tutte le durate da 1 a 120 mesi: una durata nuova del simulatore diventa una colonna nuova (da confermare)
MONTHS = {m: f"{m}m" for m in range(1, 121)}  # 1 mese non è il 33gg (preavviso)


def _attrs(tag):
    return dict(re.findall(r'([\w-]+)="([^"]*)"', tag))


def illimity(html, get=None):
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


def ifis_rendimax(html, get=None):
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


def ibonline(html, get=None):
    """Imprebanca: pulsanti <button month="6" value="2.25">."""
    rates = {}
    for m, v in re.findall(r'<button[^>]*\bmonth="(\d+)"[^>]*\bvalue="([\d.]+)"', html):
        col = MONTHS.get(int(m))
        if col and col not in rates:
            rates[col] = float(v)
    return {"imprebanca": {"rates": rates}} if rates else {}


def vivibanca(html, get):
    """ViviBanca: i tassi stanno in calc_*.js (array tasso3 = Plus, tasso4 = Extra);
    i pulsanti della pagina dicono a quale durata corrisponde ogni posizione dell'array."""
    from urllib.parse import urljoin
    base = "https://vivibanca.it/viviconto/conto-deposito-viviconto"
    arrays = {}
    for src in re.findall(r'<script[^>]+src="([^"]*calc[^"]*\.js[^"]*)"', html):
        js = get(urljoin(base, src))
        for name, body in re.findall(r"var\s+(tasso[34])\s*=\s*\[([^\]]*)\]", js):
            arrays[name] = [float(x.replace(",", ".")) for x in re.findall(r"['\"]([\d.,]+)['\"]", body)]
    out = {}
    for n, pid in (("3", "vivi-plus"), ("4", "vivi-extra")):
        tab = arrays.get("tasso" + n)
        if not tab:
            continue
        rates = {}
        for idx, months in re.findall(r'id="calc%s_(\d+)"[^>]*>\s*(\d+)\s*MESI' % n, html):
            col = MONTHS.get(int(months))
            if col and int(idx) < len(tab):
                rates[col] = tab[int(idx)]
        if rates:
            out[pid] = {"rates": rates}
    return out


# url della pagina -> lettore
SIMULATORS = [
    {"bank": "illimity", "url": "https://www.illimity.bancaifis.it/conto-deposito/", "read": illimity},
    {"bank": "Imprebanca", "url": "https://www.ibonline.it/privati/contodeposito/", "read": ibonline},
    {"bank": "ViviBanca", "url": "https://vivibanca.it/viviconto/conto-deposito-viviconto", "read": vivibanca},
    {"bank": "Banca Ifis", "url": "https://www.illimity.bancaifis.it/conto-deposito-rendimax/", "read": ifis_rendimax},
]


# simulatori "generici" (tools/simgen.py): nessuna regola scritta apposta, il programma ricava con regole fisse dove stanno
# i tassi nel codice della pagina partendo da quelli già noti. Se la pagina non risponde o non si trovano i tassi
# non succede nulla: restano le altre fonti.
GENERIC = [
    {"bank": "Mediocredito Trentino-Alto Adige", "url": "https://www.contorifugio.it/", "products": ["rifugio"]},
    {"bank": "Banca AideXa", "url": "https://www.aidexa.it/conto-deposito-cedola", "products": ["aidexa-cedola"]},
    {"bank": "Banca Progetto", "url": "https://www.bancaprogetto.it/it/privati/risparmio/conto-progetto", "products": ["progetto-libero"]},
    {"bank": "Banca Sistema", "url": "https://www.bancasistema.it/conto-deposito", "products": ["sistema-ns", "sistema-sv", "sistema-flex"]},
]
