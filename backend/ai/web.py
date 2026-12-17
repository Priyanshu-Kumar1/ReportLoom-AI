"""Web reader + lightweight retrieval (BM25-style, no embedding model -> no extra RAM/VRAM)."""
import ipaddress
import math
import re
import socket
from collections import Counter
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

from . import config

_UA = {"User-Agent": "ReportLoomBot/1.0 (+document research)"}
_WORD = re.compile(r"[a-z0-9]{2,}")


def _safe_url(url: str) -> bool:
    """Only public http(s) hosts: block localhost/private ranges (SSRF)."""
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        return False
    try:
        for info in socket.getaddrinfo(p.hostname, None):
            ip = ipaddress.ip_address(info[4][0])
            if _blocked_ip(ip):
                return False
    except (socket.gaierror, ValueError):
        return False
    return True


_NAT64 = ipaddress.ip_network("64:ff9b::/96")


def _blocked_ip(ip) -> bool:
    """True for addresses that must never be fetched (private, loopback, link-local, multicast...).

    NAT64 addresses (64:ff9b::/96, synthesized by many IPv6-only networks) just wrap a public IPv4,
    so judge the embedded IPv4 instead of rejecting them as 'reserved'.
    """
    if ip.version == 6 and ip in _NAT64:
        ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified:
        return True
    return ip.version == 4 and (ip.is_reserved or ip in ipaddress.ip_network("100.64.0.0/10"))


def fetch_text(url: str) -> dict:
    """Download one page (size-capped) and return its readable text (with timing)."""
    import time

    t0 = time.time()
    out = _fetch_text(url)
    out["ms"] = int((time.time() - t0) * 1000)
    return out


def _fetch_text(url: str) -> dict:
    if not _safe_url(url):
        return {"url": url, "ok": False, "error": "blocked or invalid URL"}
    try:
        with requests.get(url, headers=_UA, timeout=config.WEB_TIMEOUT, stream=True) as r:
            r.raise_for_status()
            if "html" not in r.headers.get("content-type", "") and "text" not in r.headers.get("content-type", ""):
                return {"url": url, "ok": False, "error": "not a text page"}
            raw = r.raw.read(config.WEB_MAX_BYTES, decode_content=True)
        soup = BeautifulSoup(raw, "html.parser")
        for t in soup(["script", "style", "nav", "footer", "header", "aside", "form", "noscript"]):
            t.decompose()
        title = (soup.title.string or "").strip() if soup.title else url
        node = soup.find("article") or soup.find("main") or soup.body or soup
        paras = [p.get_text(" ", strip=True) for p in node.find_all(["p", "li", "h1", "h2", "h3"])]
        text = "\n".join(p for p in paras if len(p) > 40)
        return {"url": url, "ok": True, "title": title, "text": text}
    except requests.RequestException as e:
        return {"url": url, "ok": False, "error": str(e)[:200]}


def chunk(text: str, size: int = config.CHUNK_CHARS) -> list[str]:
    out, cur = [], ""
    for para in text.split("\n"):
        if len(cur) + len(para) > size and cur:
            out.append(cur.strip())
            cur = ""
        cur += para + "\n"
    if cur.strip():
        out.append(cur.strip())
    return out


def _tok(s: str) -> list[str]:
    return _WORD.findall(s.lower())


def top_chunks(query: str, chunks: list[dict], k: int = config.TOP_K_CHUNKS) -> list[dict]:
    """BM25 over chunk dicts {text, source}. Returns the k best, best first."""
    if not chunks:
        return []
    docs = [_tok(c["text"]) for c in chunks]
    avg = sum(len(d) for d in docs) / len(docs) or 1
    df = Counter(t for d in docs for t in set(d))
    n, q = len(docs), set(_tok(query))
    k1, b = 1.5, 0.75
    scored = []
    for c, d in zip(chunks, docs):
        tf = Counter(d)
        s = 0.0
        for t in q:
            if t in tf:
                idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
                s += idf * tf[t] * (k1 + 1) / (tf[t] + k1 * (1 - b + b * len(d) / avg))
        scored.append((s, c))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [c for s, c in scored[:k] if s > 0]


def iter_pages(urls: list[str]):
    """Fetch URLs in parallel, yielding each page dict as soon as it finishes."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    urls = urls[: config.WEB_MAX_URLS]
    if not urls:
        return
    with ThreadPoolExecutor(max_workers=min(4, len(urls))) as ex:
        for fut in as_completed([ex.submit(fetch_text, u) for u in urls]):
            yield fut.result()


def page_to_chunks(p: dict) -> tuple[list[dict], dict]:
    """Turn one fetched page into (chunks, report row)."""
    if not p["ok"]:
        return [], {"url": p["url"], "ok": False, "error": p["error"], "ms": p.get("ms")}
    cs = chunk(p["text"])
    chunks = [{"text": c, "source": p["url"], "title": p["title"]} for c in cs]
    return chunks, {"url": p["url"], "ok": True, "title": p["title"], "chunks": len(cs),
                    "chars": len(p["text"]), "ms": p.get("ms")}


def read_sources(urls: list[str]) -> tuple[list[dict], list[dict]]:
    """Fetch URLs in parallel. Returns (chunks, per-url report)."""
    chunks, report = [], []
    for p in iter_pages(urls):
        cs, row = page_to_chunks(p)
        chunks += cs
        report.append(row)
    return chunks, report
