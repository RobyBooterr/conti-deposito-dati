"""Controllo settimanale: prepara controllo-settimanale.txt, da incollare a mano in una chat
di IA (Copilot, Gemini, Claude, anche nelle versioni gratuite). Il testo contiene le istruzioni,
i tassi registrati e un estratto di ogni fonte; l'IA segnala le discrepanze, i tassi non cambiano.
"""
import json
import re
from pathlib import Path

COLS = ["av", "33g", "1m", "3m", "4m", "6m", "9m", "12m", "18m", "24m", "30m", "36m", "42m", "48m", "50m", "54m", "60m", "72m"]
LABEL = {"av": "a vista", "33g": "33 giorni/preavviso"}
PART = 14000  # caratteri per parte: entra nelle chat gratuite

ISTRUZIONI = """Sei un controllore di dati sui conti deposito italiani. Ti do, per ogni fonte, i tassi
lordi annui che ho registrato e un estratto del testo della fonte (sito o foglio informativo della banca).
Confronta i valori registrati con il testo. Segnala SOLO:
- un tasso registrato diverso da quello del testo (indica prodotto, durata, valore registrato, valore nel testo
  e la frase del testo che lo dimostra);
- un tasso presente nel testo per una durata che non ho registrato;
- promozioni scadute o nuove promozioni con la data.
Non inventare nulla: se il testo non basta per decidere, scrivi "non verificabile". Se tutto corrisponde
scrivi solo "OK". Rispondi in italiano, in elenco puntato breve."""


def _rates_line(p):
    vals = []
    for f, lab in (("rates", ""), ("promo", " promo")):
        for c in COLS:
            v = (p.get(f) or {}).get(c)
            if v is not None:
                vals.append(f"{LABEL.get(c, c)}{lab} {str(v).replace('.', ',')}%")
    return f"- {p['bank']} – {p['product']}: " + ("; ".join(vals) or "nessun tasso registrato")


def excerpt(text, limit=6000):
    """Le righe con percentuali o durate (con una riga di contesto), fino a limit caratteri."""
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    keep = set()
    for i, x in enumerate(lines):
        if re.search(r"\d\s*%|\bmesi\b|\bgiorni\b|\bvalid|\bfino al\b|\bscadenz", x, re.I):
            keep.update({i - 1, i, i + 1})
    out, n = [], 0
    for i in sorted(k for k in keep if 0 <= k < len(lines)):
        s = lines[i][:300]
        n += len(s) + 1
        if n > limit:
            break
        out.append(s)
    return "\n".join(out)


def blocks(rates, texts, sources):
    P = {p["id"]: p for p in rates["products"]}
    out = []
    for s in sources:
        t = texts.get(s["url"])
        prods = [P[i] for i in s["products"] if i in P]
        if not t or not prods:
            continue
        out.append(f"### Fonte: {s['bank']} ({s.get('type', 'foglio informativo')})\n{s['url']}\n"
                   "Valori registrati:\n" + "\n".join(_rates_line(p) for p in prods) +
                   "\nEstratto del testo:\n" + excerpt(t))
    return out


def write_prompt(base, rates, texts, sources, changes, problems, today):
    head = (f"CONTROLLO SETTIMANALE CONTI DEPOSITO – {today}\n\n{ISTRUZIONI}\n\n"
            "Esito del controllo automatico di oggi:\n" +
            "\n".join(f"- variazione: {c}" for c in changes) + "\n" +
            "\n".join(f"- da verificare: {c}" for c in problems) + "\n\n")
    folder = base.parent if base.name == "data" else base
    M = {}
    for name in ("manuali.js", "censire.js", "verifiche.js"):  # dati a mano scritti dalla pagina
        try:
            t = (folder / name).read_text(encoding="utf-8")
            M.update(json.loads(t[t.index("=") + 1:].strip().rstrip(";")))
        except (ValueError, OSError):
            pass
    if M:
        head += "Dati inseriti o confermati a mano dai colleghi (verifica che siano ancora validi):\n" + "\n".join(
            f"- {k}: {v.get('bank', '')} {v.get('product', '')} {v.get('rates', {})} da {v.get('by', '?')} il {v.get('saved', v.get('date', '?'))}"
            + (" (confermato a mano)" if v.get('confirmed') else "")
            for k, v in M.items()) + "\n\n"
    no_src = [p for p in rates["products"] if p.get("kind") != "ufficiale" or p.get("source") not in texts]
    tail = ("\n\nProdotti senza estratto (simulatori, comparatori o fonti non lette): verificali sul sito "
            "della banca se puoi:\n" +
            "\n".join(_rates_line(p) + f" [{p.get('kind')}, {p.get('source', '')}]" for p in no_src))
    parts, cur = [], head
    for b in blocks(rates, texts, sources):
        if len(cur) + len(b) > PART and cur != head:
            parts.append(cur)
            cur = "(continua) " + ISTRUZIONI + "\n\n"
        cur += b + "\n\n"
    parts.append(cur + tail)
    n = len(parts)
    txt = "\n\n".join(
        (f"======== PARTE {i + 1} DI {n}: incollala nella chat e aspetta la risposta ========\n" if n > 1 else "") + x
        for i, x in enumerate(parts))
    (base / "controllo-settimanale.txt").write_text(txt, encoding="utf-8")
    return n
