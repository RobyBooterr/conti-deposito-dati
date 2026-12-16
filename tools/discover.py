#!/usr/bin/env python3
"""Debug: dalla home di ogni banca cerca le pagine del conto deposito e salva l'HTML grezzo
per capire se c'è un simulatore con i tassi leggibili. Uso: discover.py OUTDIR"""
import re, sys, json
from pathlib import Path
from urllib.parse import urljoin, urlparse
import requests
from fetchtext import UA

OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
HOMES = [x.split("|") for x in (Path(__file__).parent / "debug_homes.txt").read_text().splitlines() if x.strip()]
KEY = re.compile(r"deposit|vincol|rifugio|risparm|time-deposit|cashpark|conto-yes|contote|twist|extraclick|supersmart|arancio", re.I)
S = requests.Session(); S.headers.update({"User-Agent": UA, "Accept-Language": "it-IT,it"})
report = []

def get(u):
    try:
        r = S.get(u, timeout=30); return r.status_code, r.url, r.text
    except Exception as e:
        return "ERR", u, str(e)

for n, (bank, home, *extra) in enumerate(HOMES):
    code, final, html = get(home)
    links = set(extra)
    if code == 200:
        for h in re.findall(r'href="([^"#]+)"', html):
            u = urljoin(final, h)
            if urlparse(u).netloc.split(":")[0].endswith(".".join(urlparse(final).netloc.split(".")[-2:])) and KEY.search(u) and not u.lower().endswith(".pdf"):
                links.add(u.split("?")[0])
    links = sorted(links, key=len)[:8]
    for k, u in enumerate([home] + links):
        c, f, h = (code, final, html) if k == 0 else get(u)
        pct = len(re.findall(r"\d[,.]\d{1,2}\s?%", h)) if c == 200 else 0
        sim = len(re.findall(r"simulat|calcola", h, re.I)) if c == 200 else 0
        data = len(re.findall(r"data-[a-z-]*(rate|tass|rend)[a-z-]*=", h, re.I)) if c == 200 else 0
        name = f"{n:02d}-{k}.html"
        if c == 200 and k > 0:
            (OUT / name).write_text(h, encoding="utf-8")
        report.append(f"{name}\t{bank}\t{c}\tpct={pct}\tsim={sim}\tdata={data}\t{f}")
(OUT / "_report.tsv").write_text("\n".join(report) + "\n")
print("\n".join(report))
