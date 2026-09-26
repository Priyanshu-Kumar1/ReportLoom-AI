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

from ai import autocomplete, charts, market, pipeline, research, templates, web  # noqa: E402
from ai.router import Endpoint, ModelRouter, NoModelAvailable  # noqa: E402

LOREM = ("analysis of the topic shows consistent evidence across several independent aspects and contexts " * 4).split()


def make_server(name: str, delay: float = 0.0, json_ok: bool = True, words: int = 300, short_first: bool = False, pages: int = 3,
                math: bool = False, abstract: str | None = None, heading: str | None = None, points: list | None = None,
                plan_json: dict | None = None):
    calls = collections.Counter()
    calls.prompts = []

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
                kind, txt = "size", (json.dumps({"title": "A Study of X", "pages": pages, "keywords": ["x", "y", "z"], "math": math}) if json_ok else "no json")
            elif "whether writing a document needs" in sysmsg:
                kind, txt = "plan", json.dumps(plan_json or {"needs_web": False, "news": False, "papers": False, "queries": [], "reason": "timeless"})
            elif "outlining" in sysmsg:
                kind = "outline"
                n = int(user.split("Number of sections:")[1].split()[0])
                txt = json.dumps({"sections": [{"heading": heading or f"Topic Heading {i}", "points": points or ["p1", "p2", "p3"]} for i in range(n)]}) if json_ok else "no json"
            elif "expert author" in sysmsg:
                kind = "write"
                calls.prompts.append(user)
                first = not any("too short" in m["content"] for m in body["messages"])
                n = 20 if (short_first and first) else words
                txt = " ".join(LOREM[i % len(LOREM)] for i in range(n)) + " [9]"  # [9] is an invented citation
            elif "abstracts" in sysmsg:
                kind, txt = "abstract", abstract or f"abstract text from {name}"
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


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(research, "gather", lambda plan, topic: iter(()))
    monkeypatch.setattr(market, "fetch_fx", lambda *a, **k: None)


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
    assert q_calls["polish"] == 3 and out["abstract"].startswith("polished by gemma")
    tiers = [s["tier"] for s in out["sections"]]
    assert tiers[0] == "quality" and tiers[-1] == "quality" and set(tiers[1:-1]) == {"fast"}


def test_quality_polishes_everything(stack):
    _, _, q_calls, _ = stack
    pipeline.generate("Solar power", mode="quality")
    assert q_calls["polish"] == 6  # abstract + 5 sections


def test_falls_back_to_gemma_when_fast_down(stack):
    r, _, q_calls, s1 = stack
    s1.shutdown(), s1.server_close()
    r.fast[0].mark_down()
    out = pipeline.generate("Solar power", mode="fast")
    assert all(s["tier"] == "quality" for s in out["sections"]) and q_calls["write"] == 5


def test_sections_run_in_parallel(monkeypatch):
    url, _, srv = make_server("slow", delay=0.3)
    monkeypatch.setattr(pipeline, "router", _router([url]))
    t0 = time.time()
    pipeline.generate("x", mode="fast")                 # 9 calls x 0.3s = 2.7s if sequential
    assert time.time() - t0 < 2.2
    srv.shutdown()


def test_no_models_gives_clear_error(monkeypatch):
    monkeypatch.setattr(pipeline, "router", _router())
    with pytest.raises(NoModelAvailable):
        pipeline.generate("x", mode="fast")


# ---------------------------------------------------------------- live event stream
def test_event_stream_reports_every_step_in_order(stack):
    evs = list(pipeline.generate_stream("Solar power", mode="balanced"))
    kinds = [e["type"] for e in evs]
    assert kinds[0] == "start" and kinds[-1] == "done"
    steps = [e["id"] for e in evs if e["type"] == "step" and e["status"] == "done"]
    assert steps == ["resources", "research_plan", "sizing", "outline", "figures", "sections", "abstract", "polish", "references"]
    starts = [e for e in evs if e["type"] == "section" and e["status"] == "start"]
    dones = [e for e in evs if e["type"] == "section" and e["status"] == "done"]
    assert len(starts) == len(dones) == 5
    assert all(d["tier"] and d["model"] and d["ms"] >= 0 and d["words"] > 0 for d in dones)
    assert [e["status"] for e in evs if e["type"] == "polish"].count("done") == 3


# ---------------------------------------------------------------- sources & references
def test_references_list_only_sources_actually_read(monkeypatch, stack):
    page = {"url": "https://example.org/a", "ok": True, "title": "Solar Report", "ms": 7,
            "text": "Solar capacity in the country grew quickly as costs fell sharply over the decade. " * 12}
    bad = {"url": "http://127.0.0.1/x", "ok": False, "error": "blocked or invalid URL", "ms": 1}
    monkeypatch.setattr(pipeline, "iter_pages", lambda urls: iter([page, bad]))
    out = pipeline.generate("Solar power", urls=["u1", "u2"], mode="fast")
    assert [r["url"] for r in out["references"]] == ["https://example.org/a"] and out["references"][0]["n"] == 1
    assert all("[9]" not in s["text"] for s in out["sections"])             # invented marker stripped
    assert [s["ok"] for s in out["sources"]].count(False) == 1


# ---------------------------------------------------------------- figures (computed, never invented)
YEARS = "2019: 10\n2020: 14\n2021: 18\n2022: 25\n2023: 30"


def test_year_series_gets_a_line_chart_and_linear_forecast():
    figs, facts = charts.build_figures(YEARS, "x")
    assert len(figs) == 1 and figs[0]["type"] == "line"
    fc = figs[0]["forecast"]
    assert fc["labels"] == ["2024", "2025", "2026"] and fc["values"][0] < fc["values"][1] < fc["values"][2]
    assert "extrapolation" in figs[0]["caption"] and any("growth rate" in f for f in facts)


def test_no_numbers_means_no_chart():
    assert charts.build_figures("Some prose about solar power with no figures.", "x") == ([], [])
    assert charts.build_figures("a: 1\nb: 2", "x") == ([], [])  # fewer than 3 points


def test_category_data_gets_a_bar_chart_without_forecast():
    figs, _ = charts.build_figures("Solar: 40%\nWind: 30%\nHydro: 20%\nOther: 10%", "x")
    assert figs[0]["type"] == "bar" and figs[0]["forecast"] is None and figs[0]["unit"] == "%"


def test_csv_with_multiple_columns_gives_multiple_series():
    figs, _ = charts.build_figures("year,solar,wind\n2020,10,5\n2021,12,7\n2022,15,8\n2023,19,9", "x")
    assert len(figs) == 2 and {f["series_name"] for f in figs} == {"solar", "wind"}


def test_pipeline_attaches_figures_and_facts_to_results(stack):
    out = pipeline.generate("Solar power", data=YEARS, mode="fast")
    assert len(out["figures"]) == 1 and out["figures"][0]["forecast"]


# ---------------------------------------------------------------- text hygiene & grounding
def test_echoed_heading_and_abstract_label_are_stripped():
    assert pipeline._clean_text("Introduction\n\nThe study begins here.", "Introduction") == "The study begins here."
    assert pipeline._clean_text("Methodology  The method is simple.", "Methodology") == "The method is simple."
    assert pipeline._clean_text("Abstract: We study X.") == "We study X."
    assert pipeline._clean_text("Introductions are hard to write.", "Introduction").startswith("Introductions")


def test_overlong_sections_are_trimmed_to_budget():
    paras = "\n\n".join(" ".join(["word"] * 100) for _ in range(6))     # 600 words
    out = pipeline._trim_to_budget(paras, 300)
    assert 200 <= len(out.split()) <= 375 and out.count("\n\n") >= 1
    assert len(pipeline._trim_to_budget("one short para", 300).split()) == 3


def test_invented_numbers_are_flagged_but_supplied_ones_are_not():
    corpus = "Installed capacity: 2018: 24\n2023: 73 GW and growth of 204.2%"
    text = "Capacity rose from 24 GW to 73 GW (204.2%). Costs fell from 100 to 20 INR by 2030. 1. A list item [1]"
    flagged = pipeline.ungrounded_numbers(text, corpus)
    assert "100" in flagged and "20" in flagged and "2030" in flagged
    assert "24" not in flagged and "73" not in flagged and "204.2" not in flagged and "1" not in flagged


def test_sections_report_unverified_numbers(monkeypatch):
    url, _, srv = make_server("f")
    monkeypatch.setattr(pipeline, "router", _router([url]))
    out = pipeline.generate("Topic", mode="fast")
    # the fake model's text contains no numbers from the user's data, but plain words only -> nothing flagged
    assert all(s["unverified"] == [] for s in out["sections"]) and out["stats"]["unverified_numbers"] == 0
    srv.shutdown()


def test_section_polish_happens_in_the_background_before_the_sections_step_ends(stack):
    """Sections are polished by the big model while the pipeline is still in its sections step."""
    evs = list(pipeline.generate_stream("Solar power", mode="balanced"))
    idx = lambda pred: [i for i, e in enumerate(evs) if pred(e)]  # noqa: E731
    sections_done = idx(lambda e: e["type"] == "step" and e["id"] == "sections" and e["status"] == "done")[0]
    polish_done = idx(lambda e: e["type"] == "polish" and e["status"] == "done")
    assert len(polish_done) == 3
    assert sum(i < sections_done for i in polish_done) == 2        # intro + conclusion overlapped with writing
    assert polish_done[-1] > sections_done                          # the abstract is polished last


def test_series_name_comes_from_the_line_above_the_numbers():
    figs, _ = charts.build_figures("Installed capacity in GW\n2018: 24\n2019: 30\n2020: 36", "x")
    assert figs[0]["series_name"] == "Installed capacity (GW)"


def test_calls_are_spread_across_all_fast_endpoints(monkeypatch):
    """Regression: a counter shared between tiers made every call hit the first fast endpoint."""
    u1, c1, s1 = make_server("a")
    u2, c2, s2 = make_server("b")
    r = _router([u1, u2], [])
    for _ in range(8):
        r.chat_ex([{"role": "system", "content": "autocomplete engine"}, {"role": "user", "content": "x"}])
    assert c1["auto"] >= 3 and c2["auto"] >= 3 and c1["auto"] + c2["auto"] == 8
    s1.shutdown(), s2.shutdown()


def test_figures_reduce_the_text_budget_so_the_page_count_holds():
    roles = templates.roles_for("ieee", 3)
    plain = sum(templates.word_budgets("ieee", 3, roles))
    with_fig = sum(templates.word_budgets("ieee", 3, roles, n_figures=1))
    assert plain - with_fig >= templates.FIGURE_WORDS - 40


# ---------------------------------------------------------------- templates
def test_word_budget_scales_with_pages():
    for style in templates.STYLES:
        for p in range(1, 7):
            roles = templates.roles_for(style, p)
            assert roles[0] == "intro" and roles[-1] == "conclusion"
            total = sum(templates.word_budgets(style, p, roles))
            assert abs(total - (p * templates.WORDS_PER_PAGE - 210)) < 120


# ---------------------------------------------------------------- autocomplete & web helpers
def test_autocomplete_uses_fast_and_caches(stack):
    _, fast_calls, q_calls, _ = stack
    txt = "The quarterly revenue grew because of strong demand in"
    a, b = autocomplete.suggest(txt), autocomplete.suggest(txt)
    assert a["tier"] == "fast" and a["suggestion"].strip() and b["tier"] == "cache"
    assert fast_calls["auto"] == 1 and q_calls.total() == 0
    assert autocomplete.suggest("hi")["suggestion"] == ""


def test_bm25_ranks_relevant_chunk_first():
    chunks = [{"text": "cats sleep all day", "source": "a"}, {"text": "solar panels convert sunlight into electricity", "source": "b"}]
    assert web.top_chunks("solar electricity", chunks)[0]["source"] == "b"


def test_ssrf_blocked():
    assert not web._safe_url("http://127.0.0.1:8000/")
    assert not web._safe_url("http://192.168.1.1/")
    assert not web._safe_url("file:///etc/passwd")


# ---------------------------------------------------------------- equations and abstract grounding
def test_math_topics_require_equations_only_in_the_right_sections(monkeypatch):
    url, calls, srv = make_server("f", math=True)
    monkeypatch.setattr(pipeline, "router", _router([url]))
    pipeline.generate("Gradient descent", mode="fast")
    with_math = [p for p in calls.prompts if "LaTeX" in p]
    assert len(with_math) == 3                       # background, method, results of the 5 sections
    assert not any("LaTeX" in p for p in calls.prompts if "Write the section: Introduction" in p or "Write the section: Conclusion" in p)
    srv.shutdown()


def test_non_math_topics_do_not_ask_for_equations(monkeypatch):
    url, calls, srv = make_server("f", math=False)
    monkeypatch.setattr(pipeline, "router", _router([url]))
    pipeline.generate("A history of tea", mode="fast")
    assert not any("LaTeX" in p for p in calls.prompts)
    srv.shutdown()


def test_math_is_guessed_from_the_topic_when_the_model_gives_bad_json(monkeypatch):
    url, calls, srv = make_server("f", json_ok=False)
    monkeypatch.setattr(pipeline, "router", _router([url]))
    pipeline.generate("Gradient descent and neural network optimisation", mode="fast")
    assert any("LaTeX" in p for p in calls.prompts)
    srv.shutdown()


def test_abstract_numbers_are_checked_against_the_supplied_material(monkeypatch):
    url, _, srv = make_server("f", abstract="We reach 98.5% accuracy on 2019 to 2023 data.")
    monkeypatch.setattr(pipeline, "router", _router([url]))
    out = pipeline.generate("Solar power", data=YEARS, mode="fast")
    assert "98.5" in out["abstract_unverified"]                       # invented
    assert "2019" not in out["abstract_unverified"] and "2023" not in out["abstract_unverified"]   # from the user's data
    assert out["stats"]["unverified_numbers"] >= 1
    srv.shutdown()


def test_repeated_or_generic_headings_are_made_distinct(monkeypatch):
    url, _, srv = make_server("f", heading="Overview", points=["Atmospheric scattering of sunlight", "x", "y"])
    monkeypatch.setattr(pipeline, "router", _router([url]))
    out = pipeline.generate("Why the sky is blue", mode="fast", style="article", pages=3)
    heads = [s["heading"] for s in out["sections"]]
    assert heads[0] == "Introduction" and heads[-1] == "Conclusion"
    assert len(set(h.lower() for h in heads)) == len(heads) and "Overview" not in heads
    assert all(h for h in heads)
    srv.shutdown()
