"""Edizioni nuove dei fogli informativi, senza IA.

Molte banche pubblicano ogni edizione del foglio informativo con un nome di file diverso (data, numero di
versione, codice) e lasciano online anche quella vecchia: il programma continuerebbe a leggere il foglio
superato. Qui, con regole fisse:
- dal nome del file si ricava il "nome di base" (senza date, numeri e codici) e, se c'è, la data dell'edizione;
- nelle pagine della stessa banca lette nel giro (e nelle pagine "indice" indicate in sources.json) si cercano i
  link a PDF con lo stesso nome di base e una data più recente;
- il foglio nuovo vale solo se rilegge i tassi dello stesso conto (lo controlla scrape.py): altrimenti si tiene
  quello di prima. Un foglio di un altro prodotto ha un nome di base diverso e non viene preso.
"""
import datetime as dt
import re
import urllib.parse as up

MESI = ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre", "ottobre",
        "novembre", "dicembre"]
MESI3 = [m[:3] for m in MESI]


def nome_file(url: str) -> str:
    return up.unquote(up.urlsplit(url).path.rsplit("/", 1)[-1]).lower()


def _d(y, m, d):
    try:
        x = dt.date(int(y), int(m), int(d))
        return x.isoformat() if 2015 <= x.year <= 2100 else ""  # "1.06.00" non è una data
    except ValueError:
        return ""


DATE = [  # (espressione, funzione) nell'ordine in cui si provano
    (r"(?<!\d)(\d{1,2})[._ -](\d{1,2})[._ -](20\d{2})(?!\d)", lambda m: _d(m[3], m[2], m[1])),
    (r"(?<!\d)(20\d{2})[._ -](\d{1,2})[._ -](\d{1,2})(?!\d)", lambda m: _d(m[1], m[2], m[3])),
    (r"(?<!\d)(\d{2})(\d{2})(20\d{2})(?!\d)", lambda m: _d(m[3], m[2], m[1])),
    (r"(?<!\d)(\d{1,2})[._ -](\d{1,2})[._ -](\d{2})(?!\d)", lambda m: _d("20" + m[3], m[2], m[1])),
    (r"ed\.?[._ -]*(\d{1,2})[._ -](20\d{2})(?!\d)", lambda m: _d(m[2], m[1], 1)),
    (r"(" + "|".join(MESI + MESI3) + r")[a-z]*[._ -]*(20\d{2})(?!\d)",
     lambda m: _d(m[2], (MESI3.index(m[1][:3]) + 1), 1)),
    (r"(?<!\d)(1[6-9]\d{8})(?!\d)", lambda m: dt.datetime.utcfromtimestamp(int(m[1])).date().isoformat()),
]


def edizione(url: str) -> str:
    """Data dell'edizione scritta nel nome del file (AAAA-MM-GG), "" se non c'è."""
    n = nome_file(url)
    for rx, f in DATE:
        m = re.search(rx, n)
        if m:
            d = f(m)
            if d:
                return d
    return ""


def base(url: str) -> str:
    """Nome di base: nome del file senza estensione, date, numeri, codici e mesi."""
    n = re.sub(r"\.pdf$", "", nome_file(url))
    n = re.sub(r"(?<![a-z])[0-9a-f]{8,}(?![a-z])", " ", n)  # codici (es. 6b28ea04c3848a9b21bd0fdc_)
    n = re.sub(r"\d+", " ", n)
    parole = re.findall(r"[a-zà-ù]+", n)
    return " ".join(w for w in parole if w not in {"ed", "n", "v", "rev"} and not any(w.startswith(m) for m in MESI3 if len(w) <= 9 and w in MESI + MESI3))


def link_pdf(html: str, page_url: str) -> set:
    """Link a PDF in una pagina (href e indirizzi scritti per intero, anche nei dati della pagina)."""
    out = set()
    for h in re.findall(r"""href\s*=\s*["']([^"'#]+)""", html, re.I):
        if ".pdf" in h.lower():
            out.add(up.urljoin(page_url, h.strip()))
    for h in re.findall(r"""https?://[^"'\s<>()\\]+?\.pdf""", html, re.I):
        out.add(h)
    return {u.replace("&amp;", "&") for u in out}


def piu_recente(url: str, links: set, today: str = "9999-12-31") -> str:
    """Link con lo stesso nome di base e un'edizione più recente di quella di url ma non futura (un foglio
    pubblicato in anticipo ha tassi non ancora in vigore); "" se non c'è.
    Senza data nel nome del file non si può dire quale sia più recente: nessun cambio."""
    b, e = base(url), edizione(url)
    if not b or not e:
        return ""
    best, be = "", e
    for u in links:
        if u == url or base(u) != b:
            continue
        eu = edizione(u)
        if eu and be < eu <= today:
            best, be = u, eu
    return best
