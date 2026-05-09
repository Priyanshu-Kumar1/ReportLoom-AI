"""Research, market data and references. No network and no GPU: HTTP and the models are faked.

Run with:  python -m pytest backend/ai/tests_research.py -q
"""
import datetime
import ipaddress
import json
import math
import os
import sys
from collections import OrderedDict

import pytest
import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from ai import market, pipeline, research, web  # noqa: E402
from ai.router import Endpoint, ModelRouter  # noqa: E402
from ai.tests_pipeline import make_server  # noqa: E402

TODAY = datetime.date(2026, 11, 19)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setattr(research, "today", lambda: TODAY)
    monkeypatch.setattr(market, "today", lambda: TODAY)


class Resp:
    def __init__(self, content=b"", js=None):
        self.content, self._js = content, js
        self.text = content.decode("utf-8", "ignore") if isinstance(content, bytes) else str(content)
        self.status_code = 200

    def json(self):
        return self._js

    def raise_for_status(self):
        pass


def _router(fast=None):
    r = ModelRouter()
    r.fast, r.quality = [Endpoint(u, "fast") for u in (fast or [])], []
    return r


# --------------------------------------------------------------------------- fixtures
BING_NEWS = """<?xml version="1.0" encoding="utf-8" ?><rss version="2.0" xmlns:News="https://www.bingnews.com/search/rss"><channel>
<item><title>Rupee hits seven-month high</title><link>http://www.bing.com/news/apiclick.aspx?ref=FexRss&amp;aid=&amp;tid=1&amp;url=https%3a%2f%2fexample.com%2frupee-high&amp;c=1</link>
<description>The rupee gained 43 paise on strong inflows.</description><pubDate>Tue, 17 Nov 2026 11:25:00 GMT</pubDate><News:Source>Zee Business</News:Source></item>
<item><title>Old rupee story</title><link>http://www.bing.com/news/apiclick.aspx?url=https%3a%2f%2fexample.com%2fold&amp;c=1</link>
<description>Very old.</description><pubDate>Mon, 03 Jan 2022 10:00:00 GMT</pubDate><News:Source>Archive</News:Source></item>
</channel></rss>"""

GOOGLE_NEWS = """<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>
<item><title>Rupee ends flat as dollar firms - Reuters</title><link>https://news.google.com/rss/articles/CBMiXYZ</link>
<pubDate>Wed, 18 Nov 2026 02:21:00 GMT</pubDate><source url="https://www.reuters.com">Reuters</source></item></channel></rss>"""

BING_WEB = """<?xml version="1.0" encoding="utf-8" ?><rss version="2.0"><channel>
<item><title>Indian rupee - Wikipedia</title><link>https://en.wikipedia.org/wiki/Indian_rupee</link><description>wiki</description></item>
<item><title>Rupee outlook for 2027</title><link>https://www.example.org/outlook</link><description>Analysts expect range-bound trading.</description></item>
</channel></rss>"""

ARXIV = """<?xml version='1.0' encoding='UTF-8'?><feed xmlns="http://www.w3.org/2005/Atom">
<entry><id>http://arxiv.org/abs/2101.00001v1</id><published>2021-01-02T00:00:00Z</published>
<title>Gradient descent   in practice</title><summary>We study   convergence of gradient descent.</summary>
<author><name>Yann LeCun</name></author><author><name>Geoffrey Hinton</name></author></entry></feed>"""

CROSSREF = {"message": {"items": [
    {"title": ["Forecasting the Rupee-Dollar Exchange Rate"], "DOI": "10.1000/xyz123", "container-title": ["Journal of Finance"],
     "issued": {"date-parts": [[2019, 5]]}, "author": [{"given": "Asha", "family": "Rao"}, {"given": "Ravi", "family": "Iyer"},
     {"given": "Mei", "family": "Chen"}, {"given": "John", "family": "Smith"}], "abstract": "<jats:p>We forecast INR/USD.</jats:p>"},
    {"title": ["Gradient Descent In Practice"], "DOI": "10.1000/dup", "issued": {"date-parts": [[2020]]}, "abstract": "dup of the arXiv one"},
    {"title": ["Paper without abstract"], "DOI": "10.1000/noabs", "issued": {"date-parts": [[2018]]}}]}}

WIKI = {"query": {"pages": {"1": {"pageid": 1, "index": 1, "title": "Indian rupee", "fullurl": "https://en.wikipedia.org/wiki/Indian_rupee",
                                   "extract": "The Indian rupee is the official currency of India."}}}}


def fake_get(routes):
    def get(url, params=None, timeout=10):
        for key, val in routes.items():
            if key in url:
                if isinstance(val, Exception):
                    raise val
                return val
        raise requests.ConnectionError("no route " + url)
    return get


# --------------------------------------------------------------------------- searchers
def test_bing_news_gives_direct_links_sources_and_drops_old_items(monkeypatch):
    monkeypatch.setattr(research, "_get", fake_get({"bing.com/news": Resp(BING_NEWS.encode())}))
    items = research.search_news("rupee")
    assert [i["title"] for i in items] == ["Rupee hits seven-month high"]            # the 2022 item is outside the window
    assert items[0]["url"] == "https://example.com/rupee-high"                         # unwrapped from the Bing redirect
    assert items[0]["publisher"] == "Zee Business" and items[0]["date"] == "2026-11-17"


def test_news_falls_back_to_google_headlines(monkeypatch):
    monkeypatch.setattr(research, "_get", fake_get({"bing.com": requests.ConnectionError("down"), "news.google.com": Resp(GOOGLE_NEWS.encode())}))
    items = research.search_news("rupee")
    assert items[0]["title"] == "Rupee ends flat as dollar firms" and items[0]["publisher"] == "Reuters" and items[0]["headline_only"]


def test_web_search_skips_wikipedia_and_wiki_collector_reads_the_extract(monkeypatch):
    monkeypatch.setattr(research, "_get", fake_get({"bing.com/search": Resp(BING_WEB.encode()), "wikipedia.org/w/api": Resp(b"", WIKI)}))
    web_items = research.search_web("rupee")
    assert [w["url"] for w in web_items] == ["https://www.example.org/outlook"]
    wiki = research.search_wiki("Indian rupee")
    assert wiki[0]["text"].startswith("The Indian rupee") and wiki[0]["publisher"] == "Wikipedia"


def test_papers_merge_arxiv_and_crossref_dedupe_and_require_abstracts(monkeypatch):
    monkeypatch.setattr(research, "_get", fake_get({"arxiv.org": Resp(ARXIV.encode()), "crossref.org": Resp(b"", CROSSREF)}))
    papers = research.search_papers("gradient descent rupee forecasting", n=6)
    titles = [p["title"] for p in papers]
    assert "Gradient descent in practice" in titles and "Forecasting the Rupee-Dollar Exchange Rate" in titles
    assert titles.count("Gradient Descent In Practice") == 0 and "Paper without abstract" not in titles   # duplicate and no-abstract dropped
    arx = next(p for p in papers if p["publisher"] == "arXiv")
    assert arx["venue"] == "arXiv:2101.00001v1" and arx["authors"] == ["Yann LeCun", "Geoffrey Hinton"]
    assert next(p for p in papers if p["doi"])["snippet"] == "We forecast INR/USD."


def test_searchers_survive_failures(monkeypatch):
    monkeypatch.setattr(research, "_get", fake_get({}))
    assert research.search_news("x") == [] and research.search_web("x") == [] and research.search_wiki("x") == [] and research.search_papers("neural networks") == []


# --------------------------------------------------------------------------- IEEE references
def test_reference_formats():
    paper = dict(kind="paper", title="Forecasting the Rupee", authors=["Asha Rao", "Ravi Iyer", "Mei Chen", "John Smith"], venue="Journal of Finance",
                 date="2019-01-01", doi="10.1000/xyz", url="https://doi.org/10.1000/xyz")
    assert research.format_reference(paper, 3, "Nov. 19, 2026") == (
        "[3] A. Rao et al., “Forecasting the Rupee,” Journal of Finance, 2019. [Online]. Available: https://doi.org/10.1000/xyz")
    two = {**paper, "authors": ["Yann LeCun", "Geoffrey Hinton"]}
    assert research.format_reference(two, 1, "x").startswith("[1] Y. LeCun and G. Hinton, ")
    news = dict(kind="news", title="Rupee hits high", publisher="Reuters", date="2026-11-17", url="https://reuters.com/a")
    assert research.format_reference(news, 2, "x") == "[2] Reuters, “Rupee hits high,” Nov. 17, 2026. [Online]. Available: https://reuters.com/a"
    data = dict(kind="data", title="USD/INR reference exchange rate", date="2026-11-18", retrieved="2026-11-19", url="https://api.frankfurter.dev/x")
    assert "European Central Bank" in research.format_reference(data, 4, "x") and "retrieved Nov. 19, 2026" in research.format_reference(data, 4, "x")
    page = dict(kind="web", title="Outlook", publisher="example.org", url="https://example.org/o")
    assert research.format_reference(page, 5, "Nov. 19, 2026") == "[5] Outlook. example.org. [Online]. Available: https://example.org/o. Accessed: Nov. 19, 2026."


# --------------------------------------------------------------------------- planning
def test_currency_pair_always_triggers_live_research():
    p = research.plan("INR versus USD", "auto", llm=_router())          # no model reachable: heuristics alone decide
    assert p["needs_web"] and p["news"] and p["fx"] == ("USD", "INR") and p["finance"] and p["queries"]
    assert "currency pair" in p["reason"]


def test_timeless_topic_needs_no_internet():
    p = research.plan("Why the sky is blue", "auto", llm=_router())
    assert not p["needs_web"] and p["fx"] is None and p["queries"] == []


def test_model_decision_can_add_research_and_queries_come_from_the_topic(monkeypatch):
    url, calls, srv = make_server("f", plan_json={"needs_web": True, "news": True, "papers": True, "queries": ["solar tariffs india", "solar policy 2026"], "reason": "policy changes"})
    p = research.plan("Solar tariffs in India", "auto", llm=_router([url]))
    assert p["needs_web"] and p["papers"] and p["queries"][0] == "solar tariffs india" and calls["plan"] == 1 and p["tier"] == "fast"
    srv.shutdown()


def test_off_and_on_modes():
    assert not research.plan("INR vs USD price today", "off", llm=_router())["needs_web"]
    forced = research.plan("A history of tea", "on", llm=_router())
    assert forced["needs_web"] and forced["queries"] == ["A history of tea"]


# --------------------------------------------------------------------------- gathering
def test_gather_collects_reads_pages_and_caps_sources(monkeypatch):
    news = [dict(kind="news", title=f"Rupee dollar story {i}", url=f"https://n{i}.example.com/a", publisher="P", date=f"2026-11-{10 + i}", snippet="short snippet text " * 5) for i in range(8)]
    monkeypatch.setattr(research, "search_news", lambda q, **k: news)
    monkeypatch.setattr(research, "search_web", lambda q, **k: [dict(kind="web", title="Rupee dollar outlook", url="https://w.example.org/o", publisher="w", date="", snippet="rupee outlook " * 12)])
    monkeypatch.setattr(research, "search_wiki", lambda q, **k: [dict(kind="wiki", title="Indian rupee", url="https://en.wikipedia.org/wiki/X", publisher="Wikipedia", date="", snippet="w" * 60, text="w" * 60)])
    monkeypatch.setattr(research, "search_papers", lambda q, **k: [dict(kind="paper", title="P", url="https://doi.org/1", publisher="Crossref", date="2020-01-01", snippet="abstract " * 20, authors=["A B"], venue="J", doi="1")])
    monkeypatch.setattr(web, "fetch_text", lambda url: {"ok": url.startswith("https://n"), "text": "full article " * 60, "ms": 5, "url": url})
    monkeypatch.setattr(market, "fetch_fx", lambda b, q: fake_fx())
    plan = dict(needs_web=True, news=True, papers=True, fx=("USD", "INR"), queries=["usd inr"])
    events = list(research.gather(plan, "USD vs INR"))
    searches = [i for k, i in events if k == "search"]
    sources = [i for k, i in events if k == "source"]
    assert {s["kind"] for s in searches} == {"news", "web", "paper", "wiki", "data"}
    kinds = [s["kind"] for s in sources]
    assert kinds.count("news") == research.CAPS["news"] and "paper" in kinds and "wiki" in kinds and kinds[-1] == "data"
    read = next(s for s in sources if s.get("read"))
    assert read["url"].startswith("https://n") and len(read["text"]) > 300           # full article text used
    assert all(s["text"] for s in sources)                                              # nothing without evidence
    assert any(k == "fx" for k, _ in events)


