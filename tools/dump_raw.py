#!/usr/bin/env python3
"""Debug: salva l'HTML grezzo degli URL in tools/debug_urls.txt e gli script JS del sito
che quelle pagine caricano (per trovare da dove i simulatori prendono i tassi)."""
import re, sys
from pathlib import Path
from urllib.parse import urljoin, urlparse
import requests
from fetchtext import UA
OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
SKIP = re.compile(r"jquery|bootstrap|gtm|google|cookie|analytics|matomo|recaptcha|polyfill|swiper|slick|flickity|lodash|iubenda|onetrust|hotjar|facebook", re.I)
S = requests.Session(); S.headers.update({"User-Agent": UA})
idx = []
for i, u in enumerate(x.strip() for x in (Path(__file__).parent / "debug_urls.txt").read_text().splitlines() if x.strip()):
    try:
        r = S.get(u, timeout=45)
        (OUT / f"raw{i:02d}.html").write_bytes(r.content)
        idx.append(f"raw{i:02d}.html\t{r.status_code}\t{u}")
        host = urlparse(r.url).netloc
        js = [urljoin(r.url, x) for x in re.findall(r'<script[^>]+src="([^"]+)"', r.text)]
        js = [x for x in js if urlparse(x).netloc == host and not SKIP.search(x)][:15]
        for k, j in enumerate(js):
            try:
                rj = S.get(j, timeout=30)
                (OUT / f"raw{i:02d}-js{k:02d}.js").write_bytes(rj.content)
                idx.append(f"raw{i:02d}-js{k:02d}.js\t{rj.status_code}\t{j}")
            except Exception as e:
                idx.append(f"raw{i:02d}-js{k:02d}\tERR\t{j} {e}")
    except Exception as e:
        idx.append(f"raw{i:02d}\tERR\t{u} {e}")
(OUT / "_index.tsv").write_text("\n".join(idx) + "\n")
