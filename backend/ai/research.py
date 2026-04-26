"""Live research: decide whether a topic needs the internet, then collect news, web pages, papers and market data.

Sources used (all free and key-less):
  news    Bing News RSS (direct publisher links + dates); Google News RSS as a fallback
  web     Bing web RSS
  wiki    Wikipedia API
  paper   arXiv API + Crossref API (abstracts)
  data    ECB reference exchange rates via Frankfurter (see market.py)

Privacy: search queries come from the TOPIC only. Your pasted data is never sent to a search engine.
Everything fetched is untrusted text: it is used as evidence and is never treated as instructions.
"""
import datetime
import email.utils
import json
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import parse_qs, urlparse

import requests
from bs4 import BeautifulSoup

from . import config, market, web
from .router import NoModelAvailable, router

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; AnalyDocs-research/1.0)"}
TIMEOUT = 10
CAPS = {"news": 5, "web": 3, "wiki": 1, "paper": 4, "data": 1}
NEWS_DAYS = 90

RECENT = re.compile(r"\b(today|latest|recent\w*|current\w*|now|news|price\w*|rates?|market\w*|forecast\w*|outlook|trend\w*|"
                    r"vs\.?|versus|stock\w*|inflation|economy|economic|election\w*|20(2[3-9]|3\d)|this (week|month|year)|"
                    r"crypto\w*|bitcoin|currency|exchange)\b", re.I)
PAPERS = re.compile(r"\b(research|stud(y|ies)|papers?|literature|survey|review|state[- ]of[- ]the[- ]art|algorithms?|model\w*|"
                    r"method\w*|theor(y|ies)|neural|learning|quantum|clinical|physics|chemistry|biology|engineering)\b", re.I)
FINANCE = re.compile(r"\b(price\w*|stocks?|shares?|market\w*|exchange|rates?|invest\w*|currency|forex|crypto\w*|bitcoin|"
                     r"inflation|interest|bond|trading|forecast\w*|rupee|dollar|euro|pound|yen)\b", re.I)

PLAN_SYS = (
    "You decide whether writing a document needs up-to-date or factual information from the internet. Reply with ONLY JSON: "
    '{"needs_web": bool, "news": bool, "papers": bool, "queries": [str], "reason": str}. '
    "needs_web: true for anything that depends on current events, prices, rates, recent developments, statistics or facts that "
    "may have changed; false for timeless explanations. news: true when recent events or reasons for changes matter. "
    "papers: true when scholarly or scientific literature would strengthen the document. "
    "queries: 1 to 3 short search-engine queries built ONLY from the topic (no personal data). reason: one short sentence."
)


def today() -> datetime.date:
    return datetime.date.today()


def _get(url: str, params: dict | None = None, timeout: float = TIMEOUT) -> requests.Response:
    r = requests.get(url, params=params, headers=HEADERS, timeout=timeout)
    r.raise_for_status()
    return r


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", BeautifulSoup(html or "", "html.parser").get_text(" ", strip=True)).strip()


def _iso(pub: str) -> str:
    try:
        return email.utils.parsedate_to_datetime(pub).date().isoformat()
    except (TypeError, ValueError):
        return ""


def _domain(url: str) -> str:
    return re.sub(r"^www\.", "", urlparse(url).netloc)


def _real_url(link: str) -> str:
    """Bing wraps links as bing.com/news/apiclick.aspx?...&url=<real>."""
    q = parse_qs(urlparse(link).query)
    return q.get("url", [link])[0]


def _children(el, name: str):
    return [c for c in el if c.tag.split("}")[-1].lower() == name.lower()]


# ============================================================================ planning
def plan(topic: str, mode: str = "auto", llm=None) -> dict:
    """Decide what to research. mode: auto (model decides) | on | off. `llm` is the model router to ask."""
    pair = market.detect_pair(topic)
    heur_web = bool(RECENT.search(topic)) or bool(pair)
    heur_papers = bool(PAPERS.search(topic))
    out = dict(needs_web=heur_web, news=bool(pair) or bool(RECENT.search(topic)), papers=heur_papers, fx=pair,
               queries=[], reason="", tier=None, url=None, ms=0, mode=mode, finance=bool(FINANCE.search(topic)) or bool(pair))
    if mode == "off":
        return {**out, "needs_web": False, "news": False, "papers": False, "fx": None, "reason": "Web research is switched off."}
    try:
        r = (llm or router).chat_ex([{"role": "system", "content": PLAN_SYS},
                            {"role": "user", "content": f"Today is {today().isoformat()}.\nTopic: {topic}"}],
                           prefer="fast", max_tokens=220, temperature=0.1)
        m = re.search(r"\{.*\}", r["text"], re.S)
        j = json.loads(m.group(0)) if m else {}
        out.update(tier=r["tier"], url=r["url"], ms=r["ms"])
        out["needs_web"] = bool(j.get("needs_web", heur_web)) or heur_web      # the heuristics can only add research, never remove it
        out["news"] = bool(j.get("news", out["news"])) or out["news"]
        out["papers"] = bool(j.get("papers", heur_papers)) or heur_papers
        out["queries"] = [re.sub(r"\s+", " ", str(q)).strip()[:90] for q in (j.get("queries") or []) if str(q).strip()][:3]
        out["reason"] = str(j.get("reason") or "")[:200]
    except (NoModelAvailable, ValueError, json.JSONDecodeError):
        pass
    if mode == "on":
        out.update(needs_web=True)
    if out["needs_web"]:
        if not out["queries"]:
            out["queries"] = [topic[:90]]
        if out["news"] and not any("news" in q.lower() for q in out["queries"]) and len(out["queries"]) < 3 and not pair:
            out["queries"].append((topic + " latest news")[:90])
        if not out["reason"]:
            out["reason"] = ("The topic involves a currency pair, so live rates and news are needed." if pair
                             else "The topic depends on current or factual information.")
    return out


