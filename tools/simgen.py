"""Simulatori "generici", senza IA e senza regole scritte per ogni banca.

Molti simulatori hanno i tassi già scritti nel codice della pagina, accanto alla durata, per esempio
    <div data-months="12" data-tax="3.60">          (Conto Rifugio)
    "period":12,"title":"12 mesi",…,"annualGrossRate":3.7   (AideXa)
Il programma parte dai tassi che conosce già (letti dal foglio informativo) e cerca nel codice della
pagina lo stesso numero con accanto il numero della durata. Da lì ricava un "modello" del pezzo di codice
(es. data-months="{D}" data-tax="…"): se almeno due durate dello stesso conto hanno lo stesso modello,
il modello vale per quel conto e ogni giorno si rileggono i tassi con quello. Lo stesso modello con un
altro numero di mesi è una durata nuova.

Per i conti con un solo tasso (A vista o 33gg, senza numero di mesi) vale il nome del campo del codice,
es. "standardInterest":1 o "promoInterest":4, purché quel nome contenga rate/interest/tasso e sia l'unico
con quel valore.

Prudenza: un modello vale solo se ridà esattamente i tassi noti; se un giorno trova valori diversi tra loro
per la stessa durata, quella durata non si legge (resta il foglio informativo).
"""
import functools
import re
import time

from anchors import col_months

VAL = re.compile(r"(?<![\w.,])(\d{1,2}(?:[.,]\d{1,4})?)(?![\w]|[.,]\d)")
INT = re.compile(r"(?<![\w.,])(\d{1,3})(?![\w]|[.,]\d)")
NUMRE = r"(\d{1,2}(?:[.,]\d{1,4})?)"
KEY = re.compile(r"([A-Za-z_]*(?:[Rr]ate|[Ii]nterest|[Tt]ass[oi])[A-Za-z_]*)(\\?[\"'])?\s*[:=]\s*(\\?[\"'])?$")
WIN = 250
# fine di un elemento e inizio del successivo: durata e tasso devono stare nello stesso elemento
SEP = re.compile(r"\}\s*,?\s*\\?\{|</(?:div|tr|li|button|option|td)>\s*<|\]\s*,\s*\[")


def _num(s):
    return float(s.replace(",", "."))


def _same(tok, v):
    x = _num(tok)
    if abs(x - v) < 1e-9:
        return 1
    if "." in tok and x < 0.2 and abs(x * 100 - v) < 1e-6:  # 0.036 = 3,6%
        return 100
    return 0


def _pattern(s, a, b, vs, ve, m):
    """Espressione regolare del pezzo di codice s[a:b]: il tasso (vs:ve) diventa il valore da leggere,
    il numero dei mesi diventa {D}, gli altri numeri decimali e i codici casuali lunghi diventano generici."""
    out, i = [], a
    toks = []
    for x in INT.finditer(s, a, b):
        if int(x.group(1)) == m and not (x.start() < ve and x.end() > vs):
            toks.append((x.start(), x.end(), "{D}"))
    toks.append((vs, ve, "{V}"))
    for x in re.finditer(r"\d+[.,]\d+", s[a:b]):
        st, en = a + x.start(), a + x.end()
        if not any(st < t[1] and en > t[0] for t in toks):
            toks.append((st, en, r"\d+(?:[.,]\d+)?"))
    for x in re.finditer(r"[A-Za-z0-9_-]{16,}", s[a:b]):
        st, en = a + x.start(), a + x.end()
        w = x.group(0)
        if re.search(r"\d", w) and re.search(r"[A-Za-z]", w) and not any(st < t[1] and en > t[0] for t in toks):
            toks.append((st, en, r"[A-Za-z0-9_-]+"))
    toks.sort()
    for st, en, rep in toks:
        out.append(re.sub(r"\\\s+|\s+", r"\\s*", re.escape(s[i:st])))
        out.append(rep)
        i = en
    out.append(re.sub(r"\\\s+|\s+", r"\\s*", re.escape(s[i:b])))
    # più spazi di fila diventano un solo \s* (tanti \s* consecutivi fanno esplodere i tempi della ricerca)
    return re.sub(r"(?:\\s\*)+", lambda _: r"\s*", "".join(out))


@functools.lru_cache(maxsize=4096)
def _compile(tpl, m=None):
    tpl = re.sub(r"(?:\\s\*)+", lambda _: r"\s*", tpl)  # anche per i modelli salvati prima di questa correzione
    first = True

    def d(_):
        nonlocal first
        if m is not None:
            return rf"(?<!\d){m}(?!\d)"
        if first:
            first = False
            return r"(?<!\d)(?P<d>\d{1,3})(?!\d)"
        return r"(?<!\d)(?P=d)(?!\d)"
    return re.compile(re.sub(r"\{D\}", d, tpl).replace("{V}", "(?P<v>" + NUMRE[1:-1] + ")"))


def _read(text, tpl, m, scale):
    vals = {round(_num(x.group("v")) * scale, 4) for x in _compile(tpl, m).finditer(text)}
    return vals.pop() if len(vals) == 1 else None


MAX_HITS = 120   # un valore che compare più di tante volte nel codice (es. "3" o "2.0") è troppo ambiguo: si salta
MAX_CANDS = 40   # e per ogni valore si provano al massimo tanti modelli (tempi di calcolo contenuti anche su pagine grandi)


def _month_cands(text, m, v):
    out = []
    hits = [x for x in VAL.finditer(text) if _same(x.group(1), v)]
    if len(hits) > MAX_HITS:
        return out
    for x in hits:
        if len(out) >= MAX_CANDS:
            break
        sc = _same(x.group(1), v)
        vs, ve = x.start(1), x.end(1)
        best = None
        for y in INT.finditer(text, max(0, vs - WIN), min(len(text), ve + WIN)):
            if y.start() < ve and y.end() > vs:
                continue
            n = int(y.group(1))
            if not 1 <= n <= 120:
                continue
            dist = vs - y.end() if y.end() <= vs else y.start() - ve
            between = text[y.end():vs] if y.end() <= vs else text[ve:y.start()]
            if SEP.search(between):
                continue
            if best is None or dist < best[0]:
                best = (dist, y.start(), y.end(), n)
        if not best or best[3] != m:
            continue
        a, b = min(best[1], vs) - 25, max(best[2], ve)
        a = max(0, a)
        while a < min(vs, best[1]) and re.match(r"[\w-]", text[a]):
            a += 1
        tpl = _pattern(text, a, min(len(text), b), vs, ve, m)
        if "{D}" in tpl:
            out.append((tpl, sc))
    return out


def calibrate(text, products, deadline=None):
    """products: [{id, rates, promo}] -> {id: {campo: {colonna: {"t": modello, "s": scala}}}}
    deadline (time.monotonic()): oltre quell'istante si smette di cercare e si tiene quello trovato fin lì."""
    anchors = {}
    seen = {}  # stesso modello provato per più durate: una sola ricerca nel codice

    def read(tpl, m, sc):
        k = (tpl, m, sc)
        if k not in seen:
            seen[k] = _read(text, tpl, m, sc)
        return seen[k]
    for p in products:
        for field in ("rates", "promo"):
            vals = {c: v for c, v in (p.get(field) or {}).items() if v is not None}
            groups = {}
            for c, v in vals.items():
                m = col_months(c)
                if m is None:
                    continue
                if deadline and time.monotonic() > deadline:
                    break
                for tpl, sc in set(_month_cands(text, m, v)):
                    if read(tpl, m, sc) == round(v, 4):
                        groups.setdefault((tpl, sc), set()).add(c)
            ok = {}
            # ogni modello deve valere per almeno due durate; prima i modelli che ne spiegano di più
            for (tpl, sc), cols in sorted(groups.items(), key=lambda g: -len(g[1])):
                cols = cols - set(ok)
                if len(cols) >= 2:
                    ok.update({c: {"t": tpl, "s": sc} for c in cols})
            # conti con un solo tasso senza mesi (A vista, 33gg): nome del campo nel codice
            for c, v in vals.items():
                if col_months(c) is not None:
                    continue
                keys = set()
                for x in VAL.finditer(text):
                    if _same(x.group(1), v) != 1:
                        continue
                    k = KEY.search(text[max(0, x.start(1) - 60):x.start(1)])
                    if k:
                        keys.add(k.group(0))
                if len(keys) == 1:
                    pre = keys.pop()
                    tpl = r"(?<![A-Za-z_])" + re.escape(pre) + "{V}"
                    if _read(text, tpl, None, 1) == round(v, 4):
                        ok[c] = {"t": tpl, "s": 1}
            if ok:
                anchors.setdefault(p["id"], {})[field] = ok
    return anchors


def apply(text, anchors):
    """-> ({id: {campo: {colonna: valore}}}, [durate nuove: (id, campo, colonna, valore)])"""
    out, new = {}, []
    for pid, fields in anchors.items():
        for field, cols in fields.items():
            for c, a in cols.items():
                v = _read(text, a["t"], col_months(c), a["s"])
                if v is not None:
                    out.setdefault(pid, {}).setdefault(field, {})[c] = v
            known = {col_months(c) for c in cols}
            for tpl, sc in {(a["t"], a["s"]) for c, a in cols.items() if "{D}" in a["t"]}:
                seen = {}
                for x in _compile(tpl).finditer(text):
                    n = int(x.group("d"))
                    seen.setdefault(n, set()).add(round(_num(x.group("v")) * sc, 4))
                for n, vs in sorted(seen.items()):
                    if 1 <= n <= 120 and n not in known and len(vs) == 1 and (pid, field, f"{n}m") not in {x[:3] for x in new}:
                        new.append((pid, field, f"{n}m", vs.pop()))
    return out, new
