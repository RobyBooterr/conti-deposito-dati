#!/usr/bin/env python3
"""Prepara la cartella del pacchetto Windows (senza l'.exe, che compila PyInstaller).

Uso: make_kit.py CARTELLA
"""
import json, shutil, sys
from pathlib import Path
import requests

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)

# pagina: legge i dati da data.js (funziona anche aperta da una cartella di rete) e la libreria Excel in locale
page = (HERE / "template.html").read_text(encoding="utf-8")
page = page.replace("/*__DATA__*/null", "window.CONTI_DATA", 1)
page = page.replace("<script>", '<script src="data.js"></script>\n<script>window.KIT=true</script>\n'
                    '<script src="manuali.js"></script>\n<script src="censire.js"></script>\n<script src="verifiche.js"></script>\n<script src="fonti.js"></script>\n<script src="dashboard.js"></script>\n<script>', 1)
# censire.js / verifiche.js: dati a mano condivisi scritti dalla pagina (manuali.js = versione precedente); non sono nel pacchetto
start = page.index("XLSX_SRC=")
end = page.index(";", start)
page = page[:start] + "XLSX_SRC='exceljs.min.js'" + page[end:]
(OUT / "Confronta_conti.html").write_text(page, encoding="utf-8")
r = requests.get("https://cdn.jsdelivr.net/npm/exceljs@4.4.0/dist/exceljs.min.js", timeout=60)
r.raise_for_status()
(OUT / "exceljs.min.js").write_bytes(r.content)

shutil.copytree(ROOT / "data", OUT / "data", dirs_exist_ok=True)
for f in ("last_run.md", "controllo-settimanale.txt"):
    (OUT / "data" / f).unlink(missing_ok=True)
shutil.copy(HERE / "sources.json", OUT / "sources.json")
shutil.copy(HERE / "fonti_superate.json", OUT / "fonti_superate.json")
# numero di versione mostrato nella pagina (Info e piè di pagina): data del pacchetto + commit
import datetime as dt, os  # noqa: E401,E402
(OUT / "VERSIONE").write_text(dt.date.today().strftime("%Y.%m.%d") + "-" + (os.environ.get("GITHUB_SHA") or "locale")[:7] + "\n", encoding="utf-8")
sys.path.insert(0, str(HERE))
from build import build  # noqa: E402
build(OUT / "data", OUT / "data.json")
for f in (ROOT / "kit").iterdir():
    shutil.copy(f, OUT / f.name)
print("Pacchetto pronto in", OUT)
