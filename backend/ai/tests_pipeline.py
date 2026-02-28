"""Run with:  python -m pytest backend/ai/tests_pipeline.py -q   (no GPU, no Django DB needed)."""
import collections
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from ai import autocomplete, charts, pipeline, templates, web  # noqa: E402
from ai.router import Endpoint, ModelRouter, NoModelAvailable  # noqa: E402

LOREM = ("analysis of the topic shows consistent evidence across several independent aspects and contexts " * 4).split()


def make_server(name: str, delay: float = 0.0, json_ok: bool = True, words: int = 300, short_first: bool = False, pages: int = 3):
    calls = collections.Counter()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, obj, code=200):
            b = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            self._send({"status": "ok"})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            time.sleep(delay)
            sysmsg = body["messages"][0]["content"]
            user = body["messages"][-1]["content"]
            if "size and title" in sysmsg:
                kind, txt = "size", (json.dumps({"title": "A Study of X", "pages": pages, "keywords": ["x", "y", "z"]}) if json_ok else "no json")
            elif "outlining" in sysmsg:
                kind = "outline"
                n = int(user.split("Number of sections:")[1].split()[0])
                txt = json.dumps({"sections": [{"heading": f"Topic Heading {i}", "points": ["p1", "p2", "p3"]} for i in range(n)]}) if json_ok else "no json"
            elif "expert author" in sysmsg:
                kind = "write"
                first = not any("too short" in m["content"] for m in body["messages"])
                n = 20 if (short_first and first) else words
                txt = " ".join(LOREM[i % len(LOREM)] for i in range(n)) + " [9]"  # [9] is an invented citation
            elif "abstracts" in sysmsg:
                kind, txt = "abstract", f"abstract text from {name}"
            elif "meticulous editor" in sysmsg:
                kind, txt = "polish", f"polished by {name} " + user[:40]
            elif "autocomplete engine" in sysmsg:
                kind, txt = "auto", f"next words from {name}"
            else:
                kind, txt = "other", "?"
            calls[kind] += 1
            self._send({"choices": [{"message": {"content": txt}}]})

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_address[1]}", calls, srv


def _router(fast=None, quality=None):
    r = ModelRouter()
    r.fast = [Endpoint(u, "fast") for u in (fast or [])]
    r.quality = [Endpoint(u, "quality") for u in (quality or [])]
    return r


@pytest.fixture
def stack(monkeypatch):
    fast_url, fast_calls, s1 = make_server("fast")
    q_url, q_calls, s2 = make_server("gemma", delay=0.3)
    r = _router([fast_url], [q_url])
    monkeypatch.setattr(pipeline, "router", r)
    monkeypatch.setattr(autocomplete, "router", r)
    autocomplete._cache.clear()
    yield r, fast_calls, q_calls, s1
    s1.shutdown(), s2.shutdown()


# ---------------------------------------------------------------- structure & length
def test_ieee_structure_is_complete_and_numbered(stack):
    _, fast_calls, q_calls, _ = stack
    out = pipeline.generate("Solar power", mode="fast")
    heads = [s["heading"] for s in out["sections"]]
    assert heads[0] == "Introduction" and heads[-1] == "Conclusion"       # required sections can never go missing
    assert [s["role"] for s in out["sections"]] == ["intro", "background", "method", "results", "conclusion"]
    assert [s["number"] for s in out["sections"]] == ["I", "II", "III", "IV", "V"]
    assert out["abstract"] and out["keywords"] == ["x", "y", "z"] and out["title"] == "A Study of X"
    assert all(s["tier"] == "fast" and s["words"] >= 200 for s in out["sections"])   # full-length sections, not a brief
    assert q_calls.total() == 0
    assert fast_calls["size"] == 1 and fast_calls["outline"] == 1 and fast_calls["write"] == 5 and fast_calls["abstract"] == 1


def test_invented_citations_are_removed_without_sources(stack):
    out = pipeline.generate("Solar power", mode="fast")
    assert all("[9]" not in s["text"] for s in out["sections"])
    assert out["references"] == []


@pytest.mark.parametrize("pages,n_sections", [(1, 3), (2, 4), (4, 6), (6, 8)])
def test_length_control(monkeypatch, pages, n_sections):
    url, _, srv = make_server("f")
    monkeypatch.setattr(pipeline, "router", _router([url]))
    out = pipeline.generate("Topic", mode="fast", pages=pages)
    assert len(out["sections"]) == n_sections and out["pages_target"] == pages
    assert out["sections"][0]["role"] == "intro" and out["sections"][-1]["role"] == "conclusion"
    srv.shutdown()


def test_model_decides_length_when_auto(monkeypatch):
    url, _, srv = make_server("f", pages=5)
    monkeypatch.setattr(pipeline, "router", _router([url]))
    assert pipeline.generate("Topic", mode="fast")["pages_target"] == 5
    srv.shutdown()


def test_styles_use_their_own_templates(monkeypatch):
    url, _, srv = make_server("f")
    monkeypatch.setattr(pipeline, "router", _router([url]))
    rep = pipeline.generate("T", mode="fast", style="report", pages=3)
    assert rep["abstract_label"] == "Executive Summary" and [s["number"] for s in rep["sections"]][0] == "1"
    art = pipeline.generate("T", mode="fast", style="article", pages=2)
    assert art["sections"][0]["number"] == "" and art["keywords"] == []
    srv.shutdown()


def test_short_model_output_is_expanded_once(monkeypatch):
    url, calls, srv = make_server("f", short_first=True)
    monkeypatch.setattr(pipeline, "router", _router([url]))
    out = pipeline.generate("Topic", mode="fast")
    assert all(s["expanded"] for s in out["sections"]) and all(s["words"] >= 200 for s in out["sections"])
    assert calls["write"] == 10
    srv.shutdown()


def test_bad_json_from_models_falls_back_to_default_outline(monkeypatch):
    url, _, srv = make_server("f", json_ok=False)
    monkeypatch.setattr(pipeline, "router", _router([url]))
    out = pipeline.generate("A long topic about many different things going on", mode="fast")
    assert out["sections"][0]["heading"] == "Introduction" and out["sections"][-1]["heading"] == "Conclusion"
    assert 1 <= out["pages_target"] <= 6 and out["title"].startswith("A long topic")
    srv.shutdown()


# ---------------------------------------------------------------- tiers & latency
def test_balanced_polishes_abstract_and_both_ends(stack):
    _, fast_calls, q_calls, _ = stack
    out = pipeline.generate("Solar power", mode="balanced")
    tiers = [s["tier"] for s in out["sections"]]
    assert tiers == ["quality", "fast", "fast", "quality"] and q_calls["n"] == 2


def test_falls_back_to_gemma_when_fast_down(stack):
    r, _, q_calls, s1 = stack
    s1.shutdown(), s1.server_close()
    r.fast[0].mark_down()
    out = pipeline.generate("Solar power", mode="fast")
    assert all(s["tier"] == "quality" for s in out["sections"]) and q_calls["n"] >= 5


def test_parallel_sections_overlap(stack):
    r, _, _, _ = stack
    t0 = time.time()
    # make fast tier slow-ish via quality order to measure parallelism: 4 sections x 0.3s
    r.fast, r.quality = r.quality, []  # gemma (0.3s) acts as the only endpoint
    pipeline.generate("x", mode="fast")
    assert time.time() - t0 < 0.3 * 5 * 0.8  # clearly less than fully sequential (1.5s)


def test_bad_plan_json_gets_default_outline(monkeypatch):
    url, _, srv = make_server("f", plan_ok=False)
    r = ModelRouter()
    r.fast, r.quality = [Endpoint(url, "fast")], []
    monkeypatch.setattr(pipeline, "router", r)
    out = pipeline.generate("Topic", mode="fast")
    assert [s["heading"] for s in out["sections"]] == ["Overview", "Key points", "Analysis", "Conclusion"]
    srv.shutdown()


def test_no_models_gives_clear_error(monkeypatch):
    r = ModelRouter()
    r.fast, r.quality = [], []
    monkeypatch.setattr(pipeline, "router", r)
    with pytest.raises(NoModelAvailable):
        pipeline.generate("x", mode="fast")


def test_autocomplete_uses_fast_and_caches(stack):
    _, fast_calls, q_calls, _ = stack
    txt = "The quarterly revenue grew because of strong demand in"
    a = autocomplete.suggest(txt)
    b = autocomplete.suggest(txt)
    assert a["tier"] == "fast" and a["suggestion"].strip() and b["tier"] == "cache"
    assert fast_calls["n"] == 1 and q_calls["n"] == 0
    assert autocomplete.suggest("hi")["suggestion"] == ""


def test_bm25_ranks_relevant_chunk_first():
    chunks = [{"text": "cats sleep all day", "source": "a"}, {"text": "solar panels convert sunlight into electricity", "source": "b"}]
    assert web.top_chunks("solar electricity", chunks)[0]["source"] == "b"


def test_ssrf_blocked():
    assert not web._safe_url("http://127.0.0.1:8000/")
    assert not web._safe_url("http://192.168.1.1/")
    assert not web._safe_url("file:///etc/passwd")
