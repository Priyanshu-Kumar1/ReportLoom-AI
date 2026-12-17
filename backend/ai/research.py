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

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; ReportLoom-research/1.0)"}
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
               queries=[], reason="", tier=None, model=None, ms=0, mode=mode, finance=bool(FINANCE.search(topic)) or bool(pair))
    if mode == "off":
        return {**out, "needs_web": False, "news": False, "papers": False, "fx": None, "reason": "Web research is switched off."}
    try:
        r = (llm or router).chat_ex([{"role": "system", "content": PLAN_SYS},
                            {"role": "user", "content": f"Today is {today().isoformat()}.\nTopic: {topic}"}],
                           prefer="fast", max_tokens=220, temperature=0.1)
        m = re.search(r"\{.*\}", r["text"], re.S)
        j = json.loads(m.group(0)) if m else {}
        out.update(tier=r["tier"], model=r["model"], ms=r["ms"])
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


# ============================================================================ searchers
def search_news(q: str, n: int = CAPS["news"], days: int = NEWS_DAYS) -> list[dict]:
    items = []
    try:
        root = ET.fromstring(_get("https://www.bing.com/news/search", {"q": q, "format": "rss", "count": n * 3}).content)
        for it in root.iter("item"):
            link = _real_url(it.findtext("link") or "")
            if not link.startswith("http"):
                continue
            src = next((c.text for c in it if c.tag.split("}")[-1].lower() == "source" and c.text), "") or _domain(link)
            items.append(dict(kind="news", title=_text(it.findtext("title")), url=link, publisher=src, date=_iso(it.findtext("pubDate")),
                              snippet=_text(it.findtext("description"))))
    except (requests.RequestException, ET.ParseError):
        items = []
    if not items:                                           # fallback: headlines only (links are Google redirect pages)
        try:
            root = ET.fromstring(_get("https://news.google.com/rss/search", {"q": f"{q} when:{days}d", "hl": "en-IN", "gl": "IN", "ceid": "IN:en"}).content)
            for it in root.iter("item"):
                s = it.find("source")
                title = _text(it.findtext("title"))
                pub = (s.text if s is not None and s.text else "") or ""
                items.append(dict(kind="news", title=re.sub(r"\s+-\s+" + re.escape(pub) + r"$", "", title), url=it.findtext("link") or "",
                                  publisher=pub, date=_iso(it.findtext("pubDate")), snippet="", headline_only=True))
        except (requests.RequestException, ET.ParseError):
            return []
    cutoff = (today() - datetime.timedelta(days=days)).isoformat()
    items = [i for i in items if not i["date"] or i["date"] >= cutoff]
    items.sort(key=lambda i: i["date"], reverse=True)
    return items[:n]


def search_web(q: str, n: int = CAPS["web"]) -> list[dict]:
    try:
        root = ET.fromstring(_get("https://www.bing.com/search", {"q": q, "format": "rss", "count": n * 3}).content)
    except (requests.RequestException, ET.ParseError):
        return []
    out = []
    for it in root.iter("item"):
        link = it.findtext("link") or ""
        if not link.startswith("http") or "wikipedia.org" in link:      # Wikipedia has its own collector
            continue
        out.append(dict(kind="web", title=_text(it.findtext("title")), url=link, publisher=_domain(link), date=_iso(it.findtext("pubDate")),
                        snippet=_text(it.findtext("description"))))
    return out[:n]


def search_wiki(q: str, n: int = CAPS["wiki"]) -> list[dict]:
    try:
        j = _get("https://en.wikipedia.org/w/api.php", {
            "action": "query", "generator": "search", "gsrsearch": q, "gsrlimit": n, "prop": "extracts|info", "inprop": "url",
            "exintro": 1, "explaintext": 1, "exchars": 1800, "format": "json", "redirects": 1}).json()
    except (requests.RequestException, ValueError):
        return []
    pages = sorted((j.get("query") or {}).get("pages", {}).values(), key=lambda p: p.get("index", 99))
    return [dict(kind="wiki", title=p["title"], url=p.get("fullurl") or f"https://en.wikipedia.org/?curid={p['pageid']}",
                 publisher="Wikipedia", date="", snippet=p.get("extract", ""), text=p.get("extract", "")) for p in pages if p.get("extract")][:n]


_STOP = {"the", "and", "for", "with", "from", "that", "this", "into", "about", "what", "when", "how", "why", "latest", "news", "its",
         "versus", "against", "impact", "effect", "effects", "analysis", "study", "overview"}


def _terms(q: str, k: int = 5) -> list[str]:
    return [w for w in re.findall(r"[A-Za-z][A-Za-z\-]{3,}", q.lower()) if w not in _STOP][:k]


def search_papers(q: str, n: int = CAPS["paper"]) -> list[dict]:
    out, terms = [], _terms(q)
    if not terms:
        return []
    try:    # arXiv
        root = ET.fromstring(_get("https://export.arxiv.org/api/query", {
            "search_query": " AND ".join(f"all:{t}" for t in terms), "max_results": n, "sortBy": "relevance"}).content)
        ns = {"a": "http://www.w3.org/2005/Atom"}
        for e in root.findall("a:entry", ns):
            abs_url = (e.findtext("a:id", "", ns) or "").replace("http://", "https://")
            out.append(dict(kind="paper", title=re.sub(r"\s+", " ", e.findtext("a:title", "", ns)).strip(), url=abs_url,
                            authors=[a.findtext("a:name", "", ns) for a in e.findall("a:author", ns)],
                            venue="arXiv:" + abs_url.rsplit("/abs/", 1)[-1], date=(e.findtext("a:published", "", ns) or "")[:10],
                            publisher="arXiv", snippet=re.sub(r"\s+", " ", e.findtext("a:summary", "", ns)).strip(), doi=""))
    except (requests.RequestException, ET.ParseError):
        pass
    try:    # Crossref
        j = _get("https://api.crossref.org/works", {"query.bibliographic": " ".join(terms), "rows": n, "sort": "relevance",
                 "select": "title,author,issued,DOI,container-title,abstract,URL,type"}).json()
        for it in (j.get("message") or {}).get("items", []):
            if not it.get("title"):
                continue
            yr = ((it.get("issued") or {}).get("date-parts") or [[None]])[0][0]
            out.append(dict(kind="paper", title=_text(it["title"][0]), url="https://doi.org/" + it["DOI"], doi=it["DOI"],
                            authors=[(a.get("given", "") + " " + a.get("family", "")).strip() for a in it.get("author", [])],
                            venue=(it.get("container-title") or [""])[0], date=f"{yr}-01-01" if yr else "", publisher="Crossref",
                            snippet=_text(it.get("abstract", ""))))
    except (requests.RequestException, ValueError, KeyError):
        pass
    seen, uniq = set(), []
    for p in out:
        key = re.sub(r"\W+", "", p["title"].lower())
        if key and key not in seen and p["snippet"]:            # a paper without an abstract gives no evidence to cite
            seen.add(key)
            uniq.append(p)
    return uniq[:n]


# ============================================================================ gathering
def core_terms(topic: str, fx=None) -> set[str]:
    """Words a relevant source must mention. For a currency pair only currency-specific words count, so that
    'Indian films' cannot pass for 'Indian rupee'."""
    if fx:
        words = {w.lower() for c in fx for w in re.findall(r"[A-Za-z]+", market.name(c))} - {"indian", "united", "states", "new", "south"}
        return words | {c.lower() for c in fx} | {"rupees" if "INR" in fx else "", "dollars" if "USD" in fx else ""} - {""}
    return set(_terms(topic, 8))


def _relevant(item: dict, core: set[str]) -> bool:
    if not core:
        return True
    hay = (item["title"] + " " + item.get("snippet", "")).lower()
    return any(re.search(r"\b" + re.escape(t) + r"\b", hay) for t in core)


def _rank(items: list[dict], cap: int, seen: set) -> list[dict]:
    out = []
    for i in items:
        key = re.sub(r"\W+", "", i["title"].lower())[:60] or i["url"]
        if key in seen or not i["title"]:
            continue
        seen.add(key)
        out.append(i)
        if len(out) >= cap:
            break
    return out


def gather(plan_: dict, topic: str):
    """Generator: yields ("search", {...}) as each lookup finishes, then ("source", src) for every usable source.

    Source dicts carry an evidence `text` (full article when it could be read, else the snippet / abstract).
    """
    if not plan_["needs_web"]:
        return
    qs = plan_["queries"] or [topic]
    period = plan_.get("period")
    news_days = NEWS_DAYS
    if period and period[0]:                       # look back as far as the user's period starts (2 weeks to 2 years)
        try:
            news_days = max(14, min(730, (today() - datetime.date.fromisoformat(period[0])).days + 7))
        except ValueError:
            pass
    jobs = []
    for q in qs:
        if plan_["news"] or plan_["fx"]:
            jobs.append(("news", q, lambda q=q: search_news(q, days=news_days)))
        jobs.append(("web", q, lambda q=q: search_web(q)))
    if plan_["papers"]:
        jobs.append(("paper", qs[0], lambda: search_papers(qs[0])))
    # Wikipedia is for background: for a currency pair look up the currencies themselves, not the news-style query
    wiki_q = [market.name(c) for c in plan_["fx"][1:]] + [market.name(c) for c in plan_["fx"][:1]] if plan_["fx"] else [qs[0]]
    jobs.append(("wiki", wiki_q[0], lambda: search_wiki(wiki_q[0])))
    fx_job = None
    if plan_["fx"]:
        fx_job = ("data", "/".join(plan_["fx"]), lambda: market.fetch_fx(plan_["fx"][0], plan_["fx"][1], period=period))

    found: dict[str, list] = {"news": [], "web": [], "paper": [], "wiki": []}
    fx = None
    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = {ex.submit(fn): (kind, q) for kind, q, fn in jobs}
        if fx_job:
            futs[ex.submit(fx_job[2])] = ("data", fx_job[1])
        for fut in as_completed(futs):
            kind, q = futs[fut]
            try:
                res = fut.result()
            except Exception:  # noqa: BLE001 - one failing lookup must not stop the others
                res = None
            if kind == "data":
                fx = res
                yield "search", dict(kind="data", query=q, count=1 if res else 0)
            else:
                found[kind] += res or []
                yield "search", dict(kind=kind, query=q, count=len(res or []))

    seen: set = set()
    core = core_terms(topic, plan_["fx"])
    keep = lambda kind: [i for i in found[kind] if _relevant(i, core)]          # noqa: E731 - drop off-topic hits
    chosen = (_rank(sorted(keep("news"), key=lambda i: i["date"], reverse=True), CAPS["news"], seen) +
              _rank(keep("web"), CAPS["web"], seen) + _rank(keep("wiki"), CAPS["wiki"], seen) +
              _rank(found["paper"], CAPS["paper"], seen))

    # read the full text of news/web pages where possible (several publishers block bots: then the snippet is used)
    to_read = [c for c in chosen if c["kind"] in ("news", "web") and c["url"].startswith("http") and not c.get("headline_only")]
    with ThreadPoolExecutor(max_workers=4) as ex:
        pages = {ex.submit(web.fetch_text, c["url"]): c for c in to_read}
        for fut in as_completed(pages):
            c = pages[fut]
            try:
                p = fut.result()
            except Exception:  # noqa: BLE001
                p = {"ok": False}
            if p.get("ok") and len(p.get("text", "")) > 300:
                c["text"] = p["text"][:6000]
                c["read"] = True
    for c in chosen:
        c.setdefault("text", "")
        if not c["text"]:
            # evidence rule: a news headline is enough to cite; a web page must have been read or carry a real snippet
            min_snip = 40 if c["kind"] == "news" else 120
            c["text"] = (c["snippet"] if len(c["snippet"]) > min_snip else "") or (f"{c['title']} ({c['publisher']}, {c['date']})" if c["kind"] == "news" else "")
        if c["text"]:
            yield "source", c
    if fx:
        yield "source", fx_source(fx)
        yield "fx", fx


def fx_source(fx: dict) -> dict:
    facts = market.analyze(fx)
    fc = market.project(fx)
    if fc:                                  # the projection is part of the citable data source, so text about it cites the right place
        facts.append(market.projection_line(fx, fc))
    return dict(kind="data", title=f"{fx['base']}/{fx['quote']} reference exchange rate", url=fx["url"], publisher="European Central Bank via Frankfurter",
                date=fx["as_of"], snippet=facts[0], text="\n".join(facts), retrieved=fx["retrieved"])


# ============================================================================ references (IEEE style)
def _initials(name: str) -> str:
    parts = name.replace(",", " ").split()
    if len(parts) < 2:
        return name
    return " ".join(p[0].upper() + "." for p in parts[:-1]) + " " + parts[-1]


def _authors(names: list[str]) -> str:
    names = [_initials(n) for n in names if n]
    if not names:
        return ""
    if len(names) > 3:
        return f"{names[0]} et al."
    return ", ".join(names[:-1]) + (", and " if len(names) > 2 else " and ") + names[-1] if len(names) > 1 else names[0]


def _pretty(d: str) -> str:
    try:
        return datetime.date.fromisoformat(d[:10]).strftime("%b. %d, %Y").replace(" 0", " ")
    except ValueError:
        return ""


def format_reference(s: dict, n: int, accessed: str) -> str:
    k, url = s["kind"], s["url"]
    if k == "paper":
        au = _authors(s.get("authors") or [])
        yr = (s.get("date") or "")[:4]
        link = f"https://doi.org/{s['doi']}" if s.get("doi") else url
        return f"[{n}] " + (f"{au}, " if au else "") + f"“{s['title']},” " + (f"{s['venue']}, " if s.get("venue") else "") + (f"{yr}. " if yr else "") + f"[Online]. Available: {link}"
    if k == "news":
        d = _pretty(s.get("date", ""))
        return f"[{n}] {s.get('publisher') or _domain(url)}, “{s['title']},” " + (f"{d}. " if d else "") + f"[Online]. Available: {url}"
    if k == "data":
        return (f"[{n}] European Central Bank, “{s['title']} (daily, as of {s['date']}),” via Frankfurter API, retrieved "
                f"{_pretty(s.get('retrieved', ''))}. [Online]. Available: {url}")
    pub = s.get("publisher") or _domain(url)
    return f"[{n}] {s['title']}. {pub}. [Online]. Available: {url}. Accessed: {accessed}."
