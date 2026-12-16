#!/usr/bin/env python3
"""Scarica ogni fonte di sources.json e salva il testo estratto in raw/ (per scrivere e controllare i parser)."""
import json, re, sys
from pathlib import Path
import requests
from fetchtext import UA, text_of

HERE = Path(__file__).resolve().parent
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "raw")
OUT.mkdir(exist_ok=True)
srcs = json.loads((HERE / "sources.json").read_text())
srcs.append({"url": "https://www.confrontaconti.it/banche-conti/banche-confrontate-confronta-conti.aspx", "bank": "confrontaconti", "products": []})
status = []
for i, s in enumerate(srcs):
    name = f"{i:02d}-" + re.sub(r"[^a-z0-9]+", "-", s["bank"].lower()).strip("-")
    try:
        r = requests.get(s["url"], headers={"User-Agent": UA, "Accept-Language": "it-IT,it"}, timeout=60)
        is_pdf = r.content[:5] == b"%PDF-"
        t = text_of(r.content, is_pdf)
        (OUT / f"{name}.txt").write_text(f"URL {s['url']}\nHTTP {r.status_code} {'pdf' if is_pdf else 'html'} {len(r.content)}B\n\n{t}", encoding="utf-8")
        status.append(f"{name}\t{r.status_code}\t{'pdf' if is_pdf else 'html'}\t{len(t)}")
    except Exception as e:
        status.append(f"{name}\tERR\t{e}")
(OUT / "_status.tsv").write_text("\n".join(status) + "\n")
print("\n".join(status))
