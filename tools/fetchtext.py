"""Scarica una fonte e ne estrae il testo (stesso metodo per calibrazione e controllo)."""
import html, io, re, time
import requests

UA = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36"


def text_of(raw: bytes, is_pdf: bool) -> str:
    if is_pdf:
        from pypdf import PdfReader
        return "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(raw)).pages)
    s = raw.decode("utf-8", "replace")
    s = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", s)
    s = re.sub(r"(?i)<(br|/p|/tr|/li|/h\d|/div)[^>]*>", "\n", s)
    s = re.sub(r"(?s)<[^>]+>", " ", s)
    return re.sub(r"[ \t]+", " ", html.unescape(s))


def fetch_raw(url: str, tries: int = 3) -> str:
    """HTML grezzo, per i simulatori (i tassi stanno negli attributi o nei JSON della pagina)."""
    return _get(url, tries).text


def fetch_text(url: str, tries: int = 3) -> str:
    r = _get(url, tries)
    return text_of(r.content, r.content[:5] == b"%PDF-")


_CACHE = {}  # un indirizzo si scarica una sola volta per giro (testo e codice della stessa pagina)


def _get(url: str, tries: int):
    if url not in _CACHE:
        try:
            _CACHE[url] = _download(url, tries)
        except Exception as e:  # anche l'errore: una pagina che non risponde non si riprova nello stesso giro
            _CACHE[url] = e
    if isinstance(_CACHE[url], Exception):
        raise _CACHE[url]
    return _CACHE[url]


def _download(url: str, tries: int):
    for n in range(tries):  # i siti delle banche a volte non rispondono al primo colpo
        try:
            r = requests.get(url, headers={"User-Agent": UA, "Accept-Language": "it-IT,it"}, timeout=45)
            if r.status_code < 500:
                break
        except requests.RequestException:
            if n == tries - 1:
                raise
        time.sleep(10 * (n + 1))
    r.raise_for_status()
    return r
