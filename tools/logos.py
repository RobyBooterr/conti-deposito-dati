#!/usr/bin/env python3
"""Scarica l'icona (favicon / apple-touch-icon) dal sito di ogni banca e la salva, ridotta a 64x64 PNG,
in data/logos.json come data URI: così la pagina mostra i loghi anche offline.
Da rilanciare solo quando si aggiunge una banca (workflow logos.yml)."""
import base64, io, json, re, sys
from pathlib import Path
from urllib.parse import urljoin
import requests
from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from fetchtext import UA  # noqa: E402

HOME = {
    "Banca Progetto": "https://www.bancaprogetto.it/", "illimity": "https://www.illimity.bancaifis.it/",
    "Banca Ifis": "https://www.bancaifis.it/", "Banca AideXa": "https://www.aidexa.it/",
    "Solution Bank": "https://www.solutionbank.it/", "IBL Banca": "https://www.iblbanca.it/",
    "Banca CF+": "https://www.bancacfplus.it/", "Cherry Bank": "https://www.cherrybank.it/",
    "Tyche Bank": "https://www.contote.it/", "Banca Più (ex Banca Privata Leasing)": "https://www.bancapiu.com/",
    "Extrabanca": "https://www.extrabanca.com/", "Guber Banca": "https://guber.it/",
    "Tinaba (Banca Profilo)": "https://www.tinaba.com/", "Poste Italiane": "https://www.poste.it/",
    "Mediocredito Trentino-Alto Adige": "https://www.contorifugio.it/",
    "Mediobanca Premier (ex CheBanca!)": "https://www.mediobancapremier.com/", "MeglioBanca": "https://www.megliobanca.it/",
    "Banca Sistema": "https://www.bancasistema.it/", "BCC Financing (ex MedioCredito FVG)": "https://www.contoforte.it/",
    "Banca Valsabbina": "https://contotwist.it/", "Igea Digital Bank": "https://www.igeadigitalbank.it/",
    "ViviBanca": "https://vivibanca.it/", "Mediocredito Centrale (Invitalia)": "https://www.mcc.it/",
    "Banca Promos": "https://www.bancapromos.it/", "Banca Popolare del Cassinate": "https://www.ioinbanca.it/",
    "ING": "https://www.ing.it/", "Santander Consumer Bank": "https://www.santanderconsumer.it/",
    "Imprebanca": "https://www.ibonline.it/", "Banca Macerata": "https://www.bancamacerata.it/",
    "Banca Widiba (MPS)": "https://www.widiba.it/", "Banca Finint": "https://www.bancafinint.com/",
    "Crédit Agricole Italia": "https://www.credit-agricole.it/", "BBVA Italia": "https://www.bbva.it/",
    "Findomestic": "https://www.findomestic.it/", "FinecoBank": "https://www.finecobank.com/",
    "Credem": "https://www.credem.it/", "BPER Banca": "https://www.bper.it/", "Banca Etica": "https://www.bancaetica.it/",
    "CA Auto Bank": "https://www.caautobank.it/", "Webank (Banco BPM)": "https://www.webank.it/",
    "Fideuram Direct": "https://www.fideuramdirect.it/",
}
S = requests.Session(); S.headers.update({"User-Agent": UA})


def candidates(home):
    out = []
    try:
        r = S.get(home, timeout=30)
        for tag in re.findall(r"<link[^>]+>", r.text, re.I):
            rel = re.search(r'rel=["\']([^"\']+)', tag, re.I)
            href = re.search(r'href=["\']([^"\']+)', tag, re.I)
            if rel and href and "icon" in rel.group(1).lower() and not href.group(1).endswith(".svg"):
                size = re.search(r'sizes=["\'](\d+)', tag)
                score = int(size.group(1)) if size else (180 if "apple" in rel.group(1).lower() else 32)
                out.append((score, urljoin(r.url, href.group(1))))
        base = r.url
    except Exception:
        base = home
    out.sort(key=lambda x: -x[0])
    return [u for _, u in out] + [urljoin(base, "/apple-touch-icon.png"), urljoin(base, "/favicon.ico")]


def logo(home):
    for u in candidates(home):
        try:
            r = S.get(u, timeout=30)
            if r.status_code != 200 or len(r.content) < 100:
                continue
            im = Image.open(io.BytesIO(r.content))
            if getattr(im, "n_frames", 1) > 1 or im.format == "ICO":
                im.size = max(im.info.get("sizes", [im.size]))
            im = im.convert("RGBA")
            if im.width < 16:
                continue
            im.thumbnail((64, 64), Image.LANCZOS)
            buf = io.BytesIO(); im.save(buf, "PNG")
            return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode(), u
        except Exception:
            continue
    return None, None


def main():
    out = HERE.parent / "data" / "logos.json"
    old = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
    res = {}
    for bank, home in HOME.items():
        uri, src = logo(home)
        if uri:
            res[bank] = uri; print("ok ", bank, src)
        elif bank in old:
            res[bank] = old[bank]; print("old", bank)
        else:
            print("NO ", bank)
    out.write_text(json.dumps(res, ensure_ascii=False, indent=0), encoding="utf-8")


if __name__ == "__main__":
    main()
