"""Lettura dei tassi senza IA: "ancore" ricavate dai dati già verificati.

Un'ancora dice: il tasso del prodotto P alla durata C è la j-esima percentuale della
k-esima riga che, tolti i numeri, ha questo testo (contesto). Finché la banca non
cambia l'impaginazione del documento, l'ancora ritrova il numero anche quando cambia.
"""
import re

PCT = re.compile(r"(?<![\d,.])(\d{1,2}(?:[,.]\d{1,4})?)\s*%")
LABELS = {
    "av": r"vista|libero|giacenz|liber[ao]|svincolabil|non vincolat",
    "33g": r"\b(33|30|31|32|35)\s*(gg|giorni)|preavviso",
    "1m": r"\b0?(1|un)\s*mese\b",
    "3m": r"\b0?(3|tre)\s*mesi|\b(90|91|92)\s*(gg|giorni)",
    "4m": r"\b0?(4|quattro)\s*mesi|\b(120|121|122|123)\s*(gg|giorni)",
    "6m": r"\b0?(6|sei)\s*mesi|\b(180|181|182|183)\s*(gg|giorni)",
    "9m": r"\b0?(9|nove)\s*mesi|\b(270|273)\s*(gg|giorni)",
    "12m": r"\b(12|dodici)\s*mesi|\b(1|un)\s*anno|\b(360|364|365|366)\s*(gg|giorni)",
    "18m": r"\b(18|diciotto)\s*mesi",
    "24m": r"\b(24|ventiquattro)\s*mesi|\b(2|due)\s*anni",
    "30m": r"\b(30|trenta)\s*mesi",
    "36m": r"\b(36|trentasei)\s*mesi|\b(3|tre)\s*anni",
    "42m": r"\b(42)\s*mesi",
    "48m": r"\b(48)\s*mesi|\b(4|quattro)\s*anni",
    "50m": r"\b(50|cinquanta)\s*mesi",
    "54m": r"\b(54)\s*mesi",
    "60m": r"\b(60|sessanta)\s*mesi|\b(5|cinque)\s*anni",
    "72m": r"\b(72)\s*mesi|\b(6|sei)\s*anni",
}


DUR = re.compile(r"\b(\d{1,3})\s*(mesi|anni)\b", re.I)


def col_months(col):
    m = re.fullmatch(r"(\d+)m", col)
    return int(m.group(1)) if m else None


def label_re(col):
    """Etichetta della durata: quelle note sopra; per una durata nuova (es. "66m") "66 mesi" (e "N anni")."""
    if col in LABELS:
        return LABELS[col]
    n = col_months(col)
    if n is None:
        return r"(?!x)x"
    return rf"\b0?{n}\s*mesi" + (rf"|\b{n // 12}\s*anni" if n % 12 == 0 else "")


def sort_cols(cols):
    """av, 33g, poi le durate in mesi in ordine."""
    return sorted(set(cols), key=lambda c: (0, 0) if c == "av" else (1, 0) if c == "33g" else (2, col_months(c) or 999))


def lines_of(text):
    out = []
    for ln in text.splitlines():
        ln = re.sub(r"\s+", " ", ln).strip()
        ln = re.sub(r"(\d)\s+,\s*(\d)", r"\1,\2", ln)      # "4 , 0 0 %" -> "4,0 0 %" (PDF con spazi)
        ln = re.sub(r"(\d),\s(\d)", r"\1,\2", ln)          # "2, 25%" -> "2,25%"
        ln = re.sub(r"(\d,\d)\s(\d)\s?%", r"\1\2%", ln)    # "2,2 0%" -> "2,20%"
        if re.fullmatch(r"(\d{1,2},\d{2,3}\s?){2,}", ln):     # riga di tabella senza "%"
            ln = " ".join(x + "%" for x in ln.split())
        if ln:
            out.append(ln)
    return out


def context(line):
    return PCT.sub("§", line)


def num(s):
    return float(s.replace(",", "."))


def index(lines):
    """[(i, contesto, k-esima occorrenza del contesto, [valori])]"""
    seen, out = {}, []
    for i, ln in enumerate(lines):
        vals = [num(m.group(1)) for m in PCT.finditer(ln)]
        if not vals:
            continue
        c = context(ln)
        k = seen.get(c, 0)
        seen[c] = k + 1
        out.append((i, c, k, vals))
    return out


def label_score(lines, i, col):
    lab = label_re(col)
    return (3 if re.search(lab, lines[i].lower()) else
            2 if re.search(lab, " ".join(lines[max(0, i - 2): i + 3]).lower()) else
            1 if re.search(lab, " ".join(lines[max(0, i - 12): i]).lower()) else 0)


def single(p):
    return len([v for f in ("rates", "promo") for v in (p.get(f) or {}).values() if v is not None]) == 1


def calibrate(text, products):
    """products: [{id, rates, promo}] -> ({id: {"rates": {col: ancora}, "promo": {...}}}, mancanti)

    Prima assegna i valori con un solo candidato; poi, per i valori ambigui (stesso tasso
    in più punti), preferisce la stessa posizione nella riga già vista per quel prodotto
    (es. colonna "Premium" della tabella) e i candidati non ancora usati.
    """
    lines = lines_of(text)
    idx = index(lines)
    wanted, cands = [], {}
    for p in products:
        for field in ("rates", "promo"):
            for col, v in (p.get(field) or {}).items():
                key = (p["id"], field, col)
                wanted.append((key, v))
                found = []
                for i, c, k, vals in idx:
                    for j, x in enumerate(vals):
                        if abs(x - v) > 1e-6:
                            continue
                        score = label_score(lines, i, col)
                        if score:
                            found.append((score, i, j, c, k))
                if not found and single(p):
                    # conto con un solo tasso (es. 33gg o 364 giorni): la durata spesso non è scritta accanto al
                    # tasso (sta nel nome del prodotto). Vale il numero senza etichetta, ma solo se nel documento
                    # quel valore compare una volta sola
                    hits = [(0, i, j, c, k) for i, c, k, vals in idx for j, x in enumerate(vals) if abs(x - v) <= 1e-6]
                    if len(hits) == 1:
                        found = hits
                if found:
                    top = max(f[0] for f in found)
                    cands[key] = [f for f in found if f[0] == top]
    used, anchors, pref = set(), {}, {}

    def take(key, f):
        sc, i, j, c, k = f
        used.add((i, j))
        pref.setdefault(key[0], []).append(j)
        anchors.setdefault(key[0], {}).setdefault(key[1], {})[key[2]] = {"ctx": c, "k": k, "j": j, "s": sc}

    for key, fs in cands.items():
        if len(fs) == 1:
            take(key, fs[0])
    for key, fs in cands.items():
        if len(fs) == 1:
            continue
        js = pref.get(key[0], [])
        best_j = max(set(js), key=js.count) if js else None
        fs = sorted(fs, key=lambda f: ((f[1], f[2]) in used, f[2] != best_j, f[1], f[2]))
        take(key, fs[0])
    missing = [f"{k[0]}.{k[1]}.{k[2]}={v}" for k, v in wanted if k not in cands]
    return anchors, missing


def apply(text, anchors):
    """-> ({id: {"rates": {col: valore}, ...}}, ancore non ritrovate)

    Un'ancora vale solo se accanto al numero c'è ancora l'etichetta della durata
    (es. "12 mesi") come al momento della calibrazione: se la banca aggiunge o toglie
    righe, il numero sbagliato non viene preso.
    """
    lines = lines_of(text)
    by = {(c, k): (i, vals) for i, c, k, vals in index(lines)}
    out, lost = {}, []
    for pid, fields in anchors.items():
        for field, cols in fields.items():
            for col, a in cols.items():
                hit = by.get((a["ctx"], a["k"]))
                if hit is None or a["j"] >= len(hit[1]) or label_score(lines, hit[0], col) < a.get("s", 1):
                    lost.append(f"{pid}.{field}.{col}")
                    continue
                out.setdefault(pid, {}).setdefault(field, {})[col] = hit[1][a["j"]]
    return out, lost


def _twin(ctx):
    """Riga con UNA sola durata scritta (es. "Vincolo 12 mesi § §") -> ("Vincolo # mesi § §", 12)."""
    ds = list(DUR.finditer(ctx))
    if len(ds) != 1:
        return None, None
    d = ds[0]
    n = int(d.group(1)) * (12 if d.group(2).lower() == "anni" else 1)
    return ctx[:d.start(1)] + "#" + ctx[d.end(1):], n


def new_durations(text, anchors, known):
    """Durate nuove, senza IA: righe "gemelle" di quelle dove si leggono già i tassi di un conto.

    Se almeno due durate già note dello stesso conto stanno su righe identiche a parte il numero
    della durata (es. "Vincolo 12 mesi 3,00%" e "Vincolo 24 mesi 3,20%") e nella stessa posizione,
    una riga uguale con un'altra durata ("Vincolo 50 mesi 3,60%") è lo stesso conto a 50 mesi.
    -> [(id, campo, colonna, valore, riga)]
    """
    lines = lines_of(text)
    idx = index(lines)
    at = {(c, k): i for i, c, k, vals in idx}

    def keys(i, c):
        """Forme della riga: la durata nella riga stessa, oppure nella riga sopra senza percentuali
        (es. "RIFUGIO 12 MESI LIQUIDAZIONE A SCADENZA:" / "Tasso fisso: 3,6%")."""
        out = []
        g, n = _twin(c)
        if g:
            out.append((("riga", g), n))
        if i > 0 and not PCT.search(lines[i - 1]):
            g2, n2 = _twin(lines[i - 1])
            if g2:
                out.append((("sopra", c), n2))
        return out
    pats = {}
    for pid, fields in anchors.items():
        for field, cols in fields.items():
            for col, a in cols.items():
                i = at.get((a["ctx"], a["k"]))
                if i is None:
                    continue
                for g, n in keys(i, a["ctx"]):
                    if n == col_months(col):
                        pats.setdefault((g, a["j"]), {}).setdefault((pid, field), set()).add(col)
    out, seen = [], set()
    for i, c, k, vals in idx:
      for g, n in keys(i, c):
        if not (1 <= n <= 120) or f"{n}m" in known:
            continue
        for j, v in enumerate(vals):
            owners = [o for o, cols in pats.get((g, j), {}).items() if len(cols) >= 2]
            if len(owners) != 1 or not (0 < v <= 10):
                continue
            pid, field = owners[0]
            key = (pid, field, f"{n}m")
            if key not in seen:
                seen.add(key)
                out.append((pid, field, f"{n}m", v, lines[i]))
    return out
