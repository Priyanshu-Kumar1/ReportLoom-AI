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

_UA = {"User-Agent": "AnalyDocsBot/1.0 (+document research)"}
_WORD = re.compile(r"[a-z0-9]{2,}")


def _safe_url(url: str) -> bool:
    """Only public http(s) hosts: block localhost/private ranges (SSRF)."""
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        return False
    try:
        for info in socket.getaddrinfo(p.hostname, None):
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                return False
    except (socket.gaierror, ValueError):
        return False
    return True


def fetch_text(url: str) -> dict:
    """Download one page (size-capped) and return its readable text."""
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


