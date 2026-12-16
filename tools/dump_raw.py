#!/usr/bin/env python3
"""Debug: salva l'HTML grezzo (con script e JSON incorporati) degli URL in tools/debug_urls.txt."""
import re, sys
from pathlib import Path
import requests
from fetchtext import UA
OUT = Path(sys.argv[1]); OUT.mkdir(exist_ok=True)
for i, u in enumerate(x.strip() for x in (Path(__file__).parent / "debug_urls.txt").read_text().splitlines() if x.strip()):
    try:
        r = requests.get(u, headers={"User-Agent": UA}, timeout=45)
        (OUT / f"raw{i:02d}.html").write_bytes(f"<!-- {u} {r.status_code} {r.url} -->\n".encode() + r.content)
    except Exception as e:
        (OUT / f"raw{i:02d}.err").write_text(f"{u}\n{e}")
