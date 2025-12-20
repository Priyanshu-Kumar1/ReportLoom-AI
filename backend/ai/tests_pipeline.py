"""Run with:  python -m pytest backend/ai/tests_pipeline.py -q   (no GPU, no Django DB needed)."""
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from ai import autocomplete, config, pipeline, web  # noqa: E402
from ai.router import Endpoint, ModelRouter, NoModelAvailable  # noqa: E402


def make_server(name: str, delay: float = 0.0, plan_ok: bool = True):
    calls = {"n": 0}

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
            calls["n"] += 1
            time.sleep(delay)
            if self.path.endswith("/completions") and "messages" not in body:
                return self._send({"choices": [{"text": f" [{name}] next words"}]})
            sysmsg = body["messages"][0]["content"]
            if "plan documents" in sysmsg:
                txt = json.dumps({"title": "T", "sections": [{"heading": f"S{i}", "goal": "g"} for i in range(4)]}) if plan_ok else "not json at all"
            else:
                txt = f"text from {name}"
            self._send({"choices": [{"message": {"content": txt}}]})

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_address[1]}", calls, srv


@pytest.fixture
def stack(monkeypatch):
    fast_url, fast_calls, s1 = make_server("fast")
    q_url, q_calls, s2 = make_server("gemma", delay=0.3)
    r = ModelRouter()
    r.fast, r.quality = [Endpoint(fast_url, "fast")], [Endpoint(q_url, "quality")]
    monkeypatch.setattr(pipeline, "router", r)
    monkeypatch.setattr(autocomplete, "router", r)
    autocomplete._cache.clear()
    yield r, fast_calls, q_calls, s1
    s1.shutdown(), s2.shutdown()


def test_fast_mode_never_touches_gemma(stack):
    r, fast_calls, q_calls, _ = stack
    out = pipeline.generate("Solar power", mode="fast")
    assert len(out["sections"]) == 4
    assert all(s["tier"] == "fast" for s in out["sections"])
    assert q_calls["n"] == 0 and fast_calls["n"] == 5  # 1 plan + 4 sections


def test_balanced_polishes_only_ends(stack):
    r, _, q_calls, _ = stack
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
