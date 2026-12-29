#!/usr/bin/env python3
"""Prova del pacchetto Windows (usata da kit-windows.yml).
prepara DIR: un conto aggiunto a mano con un link (censire.js) e una copia finta dell'elenco ConfrontaConti
             con una banca in più, come se un utente l'avesse salvata dal browser.
verifica DIR: l'estrazione deve aver riletto il conto a mano e messo la banca nuova in Da completare."""
import json, sys
from pathlib import Path

d = Path(sys.argv[2])
if sys.argv[1] == "prepara":
    cz = {"man-prova-banca-test-vincolato": {"bank": "Prova Banca Test", "product": "Vincolato", "by": "Prova",
          "date": "2026-12-29", "source": "https://www.iblbanca.it/conto_vincolato.html",
          "rates": {"3m": 2.25, "6m": 3.5, "12m": 3.75, "18m": 3.75, "24m": 3.75}}}
    (d / "censire.js").write_text("window.CONTI_CENSIRE=" + json.dumps(cz) + ";\n", encoding="utf-8")
    uni = json.loads((d / "data" / "rates.json").read_text(encoding="utf-8"))["universe"]["cc_slugs"]
    links = "".join(f'<h2><a href="https://www.confrontaconti.it/banche-conti/{s}.aspx">{n}</a></h2>\n' for s, n in uni.items())
    links += '<h2><a href="https://www.confrontaconti.it/banche-conti/banca-nuova-prova.aspx">Banca Nuova Prova</a></h2>\n'
    (d / "Banche e istituti confrontati.html").write_text(f"<html><body><h1>Banche e istituti confrontati</h1>{links}</body></html>", encoding="utf-8")
else:
    t = (d / "data.js").read_text(encoding="utf-8")
    D = json.loads(t[t.index("=") + 1:].strip().rstrip(";"))
    p = next((x for x in D["products"] if x["id"] == "man-prova-banca-test-vincolato"), None)
    print("conto a mano:", json.dumps(p, ensure_ascii=False)[:600])
    print("da completare:", D.get("da_completare"), D.get("cc_check"))
    assert p and p.get("auto_checked") and p["rates"].get("12m"), "conto a mano non riletto"
    assert [x["slug"] for x in D.get("da_completare", [])] == ["banca-nuova-prova"], "banca nuova non trovata"
    assert (d / "stato_pc.json").exists(), "stato_pc.json mancante"
    assert not (d / "controllo-settimanale.txt").exists(), "controllo-settimanale.txt non deve esserci"
    print("OK")
