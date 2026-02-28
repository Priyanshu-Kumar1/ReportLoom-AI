"""Structured document generation (IEEE-style paper / report / article).

Flow (every step is reported as an event so the UI can show exactly what is happening):
  resources -> sources -> sizing -> outline -> figures -> sections (parallel) -> abstract
            -> polish (Gemma, mode dependent) -> references -> done

Latency strategy: small fast models do sizing, outline, section drafting and the abstract. Gemma is
only used for the optional polish pass and as a fallback, so it is never on the critical path.
"""
import datetime
import json
import queue
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import charts, config, guard, templates
from .router import NoModelAvailable, router
from .web import iter_pages, page_to_chunks, top_chunks

LATEX_RULE = (
    "Mathematics: only when the content really needs a formula, write it in LaTeX, inline as $...$ or as a "
    "display equation on its own line as $$...$$. Never use LaTeX for ordinary prose."
)

SIZE_SYS = (
    "You size and title documents. Reply with ONLY JSON: "
    '{"title": str, "pages": int, "keywords": [str], "math": bool}. '
    "pages: 1-2 for narrow or simple topics, 3-4 for typical topics, 5-6 for broad or technical topics or "
    "when a lot of source material or data is supplied. keywords: 4-6 index terms. title: specific and professional. "
    "math: true only if the topic is mathematical, scientific or algorithmic enough that equations belong in the document."
)
OUTLINE_SYS = (
    "You are a technical editor outlining a document. Reply with ONLY JSON: "
    '{"sections": [{"heading": str, "points": [str]}]}. Return exactly the requested number of sections in '
    "the requested order. Each section gets 3-4 specific points that it must cover. Keep standard names for "
    "Introduction and Conclusion; make every other heading distinct and specific to the topic (never 'Overview')."
)
WRITE_SYS = (
    "You are an expert author writing one section of a complete, publication-quality document. "
    "Write substantive, well-organised prose in several full paragraphs separated by blank lines. "
    "Use ONLY the supplied notes, data and facts for specifics: never invent statistics, dates, names, quotes "
    "or sources. If a number is not in the supplied notes, data or facts, do NOT write any number: use words "
    "such as 'substantially' or 'a large share' instead. Do not repeat the section heading. "
    "Do not write bullet lists unless the content is truly a list. "
    "Cite a source as [n] only for facts that come from the note numbered n. " + LATEX_RULE
)


# ---------------------------------------------------------------------------------------------
def _ev(type_: str, **kw) -> dict:
    return {"type": type_, **kw}


def _json_from(text: str) -> dict | None:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def _words(s: str) -> int:
    return len(s.split())


def _clean_citations(text: str, n_sources: int) -> str:
    """Drop [n] markers that point at a source that does not exist (small models invent them)."""
    def repl(m):
        return m.group(0) if 1 <= int(m.group(1)) <= n_sources else ""
    return re.sub(r"\s*\[(\d{1,2})\]", repl, text)


def _clean_text(text: str, heading: str | None = None) -> str:
    text = re.sub(r"^#+\s.*$", "", text, flags=re.M)         # stray markdown headings
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)              # bold markers
    text = text.strip()
    # Small models like to echo the heading or an "Abstract:" label at the top: drop it.
    for label in filter(None, [heading, "Abstract", "Summary", "Executive Summary"]):
        text = re.sub(rf"^\s*{re.escape(label)}\s*[:\-–—]?\s*(\n+|\s{{2,}}|(?<=:)\s)", "", text, count=1, flags=re.I)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _trim_to_budget(text: str, target: int) -> str:
    """Models overshoot length. Drop trailing paragraphs while far over budget (keep at least two)."""
    paras = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
    while len(paras) > 2 and _words("\n\n".join(paras)) > target * 1.25:
        paras.pop()
    return "\n\n".join(paras)


_NUM = re.compile(r"(?<![\w\[])\d[\d,]*(?:\.\d+)?(?![\w\]])")


def ungrounded_numbers(text: str, corpus: str) -> list[str]:
    """Numbers in the text that appear nowhere in the user's data, the fetched notes or the computed facts.

    Small models invent statistics. We cannot remove them safely, so we flag them for the author.
    """
    allowed = {m.group(0).replace(",", "").rstrip(".") for m in _NUM.finditer(corpus)}
    out = []
    for line in text.splitlines():
        line = re.sub(r"^\s*\d+[.)]\s", "", line)          # list numerals such as "1. "
        line = re.sub(r"\$\$?.+?\$\$?", "", line)           # LaTeX is checked by eye, not here
        for m in _NUM.finditer(line):
            tok = m.group(0).replace(",", "").rstrip(".")
            if len(tok.replace(".", "")) >= 2 and tok not in allowed and m.group(0) not in out:
                out.append(m.group(0))
    return out


# ---------------------------------------------------------------------------------------------
_MATHY = re.compile(r"\b(math\w*|equation|formula|algorithm|gradient|derivative|integral|probabilit\w*|statistic\w*|"
                    r"physics|theorem|optimi[sz]ation|regression|neural|quantum|calculus|algebra|signal|entropy)\b", re.I)


def size_document(topic, data, urls_ok, style, pages_req, chunks):
    notes = "\n".join(c["text"][:250] for c in top_chunks(topic, chunks, 2))
    user = f"Topic: {topic}\nDocument type: {templates.STYLES[style]['label']}\nUser data: {data[:1200]}\nSource notes:\n{notes}"
    try:
        r = router.chat_ex([{"role": "system", "content": SIZE_SYS}, {"role": "user", "content": user}],
                           prefer="fast", max_tokens=200, temperature=0.2)
    except NoModelAvailable:
        raise
    j = _json_from(r["text"]) or {}
    pages = pages_req or (templates.clamp_pages(j["pages"]) if "pages" in j
                          else templates.heuristic_pages(topic, data, urls_ok))
    kws = [str(k).strip() for k in (j.get("keywords") or []) if str(k).strip()][:6]
    math = bool(j["math"]) if "math" in j else bool(_MATHY.search(topic))
    return dict(title=str(j.get("title") or topic).strip()[:160], pages=pages, keywords=kws, math=math,
                tier=r["tier"], url=r["url"], ms=r["ms"])


def make_outline(topic, title, style, roles, budgets, data, chunks):
    spec = "\n".join(f"{i}. role={r}; default heading '{templates.ROLES[r]['heading']}': {templates.ROLES[r]['brief']}"
                     for i, r in enumerate(roles, 1))
    notes = "\n".join(c["text"][:300] for c in top_chunks(topic, chunks, 3))
    user = (f"Title: {title}\nTopic: {topic}\nStyle: {templates.STYLES[style]['label']}\n"
            f"Number of sections: {len(roles)}\nSections in order:\n{spec}\nUser data: {data[:1200]}\nNotes:\n{notes}")
    r = router.chat_ex([{"role": "system", "content": OUTLINE_SYS}, {"role": "user", "content": user}],
                       prefer="fast", max_tokens=700, temperature=0.3)
    got = (_json_from(r["text"]) or {}).get("sections") or []
    out = []
    for i, role in enumerate(roles):
        g = got[i] if i < len(got) and isinstance(got[i], dict) else {}
        heading = str(g.get("heading") or "").strip()
        if role in ("intro", "conclusion") or not heading or len(heading) > 90:
            heading = templates.ROLES[role]["heading"]
        pts = [str(p).strip() for p in (g.get("points") or []) if str(p).strip()][:5]
        if not pts:
            pts = [templates.ROLES[role]["brief"]]
        out.append(dict(role=role, heading=heading, points=pts, target_words=budgets[i]))
    # Headings must be distinct and specific: small models often answer "Overview" for every body section.
    seen: set[str] = set()
    for i, o in enumerate(out, 1):
        key = o["heading"].strip().lower()
        if key in seen or key in ("overview", "body", "main body", "section"):
            first = o["points"][0].strip()
            generic = first == templates.ROLES[o["role"]]["brief"] or len(first) > 70
            o["heading"] = f"Part {i}" if generic else " ".join(first.split()[:6]).strip(" .,:;").title()
            if o["heading"].lower() in seen:             # even the derived title can collide
                o["heading"] = f"Part {i}"
            key = o["heading"].lower()
        seen.add(key)
    return out, dict(tier=r["tier"], url=r["url"], ms=r["ms"])


def write_section(ctx: dict, spec: dict, headings: list[str], chunks, fact_lines) -> dict:
    topic, title, data = ctx["topic"], ctx["title"], ctx["data"]
    hits = top_chunks(f"{topic} {spec['heading']} {' '.join(spec['points'])}", chunks)
    src_index = {s["url"]: s["n"] for s in ctx["source_list"]}
    notes = "\n---\n".join(f"[{src_index.get(h['source'], '?')}] {h['text']}" for h in hits) or "(no web notes)"
    facts = ("\nComputed data facts (quote these exactly):\n" + "\n".join(fact_lines)) \
        if fact_lines and spec["role"] in ("results", "findings", "discussion", "body") else ""
    fig_note = ""
    if ctx["figures"] and spec["role"] in ("results", "findings"):
        fig_note = "\nFigures that will appear in this section: " + "; ".join(f["caption"] for f in ctx["figures"]) + \
                   " Refer to them by number in the text."
    target = spec["target_words"]
    math_note = ""
    if ctx.get("math") and spec["role"] in ("background", "method", "results", "findings", "discussion", "body"):
        math_note = ("\nThis is a mathematical topic: include 1 or 2 essential equations for this section in LaTeX, each as "
                     "display math on its own line ($$...$$), and define every symbol in the sentence after it.")
    user = (
        f"Document title: {title}\nTopic: {topic}\nAll sections: {', '.join(headings)}\n"
        f"Write the section: {spec['heading']}\nPurpose: {templates.ROLES[spec['role']]['brief']}\n"
        f"Cover these points in order: " + "; ".join(spec["points"]) + "\n"
        f"Length: about {target} words (no more than {int(target * 1.2)}, at least {int(target * 0.8)}).\n"
        f"User data:\n{data[:3000] or '(none)'}\nNotes:\n{notes}{facts}{fig_note}{math_note}"
    )
    msgs = [{"role": "system", "content": WRITE_SYS}, {"role": "user", "content": user}]
    max_tok = min(1200, int(target * 1.8) + 80)
    t0 = time.time()
    r = router.chat_ex(msgs, prefer="fast", max_tokens=max_tok, temperature=0.5)
    text, expanded = _clean_text(r["text"], spec["heading"]), False
    if _words(text) < target * 0.6:  # small models tend to under-write: ask once for more depth
        r2 = router.chat_ex(msgs + [
            {"role": "assistant", "content": text},
            {"role": "user", "content": f"This is too short. Rewrite the complete section at about {target} words "
                                        "with more depth, explanation and concrete detail from the notes. Return only the section text."},
        ], prefer="fast", max_tokens=max_tok, temperature=0.5)
        t2 = _clean_text(r2["text"], spec["heading"])
        if _words(t2) > _words(text):
            text, r, expanded = t2, r2, True
    text = _trim_to_budget(_clean_citations(text, len(ctx["source_list"])), target)
    return dict(heading=spec["heading"], role=spec["role"], text=text, words=_words(text), tier=r["tier"], url=r["url"],
                ms=int((time.time() - t0) * 1000), fallbacks=r["fallbacks"], expanded=expanded,
                cites=sorted({int(n) for n in re.findall(r"\[(\d{1,2})\]", text)}),
                unverified=ungrounded_numbers(text, ctx["corpus"]))


def write_abstract(ctx, sections):
    label = templates.STYLES[ctx["style"]]["abstract_label"]
    body = "\n\n".join(f"{s['heading']}: {s['text'][:450]}" for s in sections)
    user = (f"Title: {ctx['title']}\nWrite the {label} for this document in ONE paragraph of about "
            f"{templates.ABSTRACT_WORDS} words: state the problem, the approach, the main findings and the "
            f"significance. No citations, no bullet points, no heading. Mention only what the content below actually says: "
            f"no extra datasets, experiments or numbers.\n\nDocument content:\n{body}")
    r = router.chat_ex([{"role": "system", "content": "You write precise, self-contained abstracts. Use only facts present in the content."},
                        {"role": "user", "content": user}], prefer="fast", max_tokens=380, temperature=0.3)
    return dict(text=_clean_text(r["text"]).replace("\n", " "), tier=r["tier"], url=r["url"], ms=r["ms"])


def polish(text: str, what: str) -> dict:
    r = router.chat_ex(
        [{"role": "system", "content": "You are a meticulous editor. Improve clarity, flow and academic tone. Keep every fact, number, "
                                       "[n] citation marker and LaTeX formula unchanged. Return only the revised text."},
         {"role": "user", "content": text}],
        prefer="quality", max_tokens=min(1400, int(_words(text) * 2) + 120), temperature=0.3)
    return dict(text=_clean_text(r["text"]), tier=r["tier"], url=r["url"], ms=r["ms"])


# ---------------------------------------------------------------------------------------------
def generate_stream(topic: str, data: str = "", urls: list[str] | None = None, mode: str = "balanced",
                    style: str = "ieee", pages: int | None = None):
    """Generator of event dicts. The final event is {"type": "done", "result": {...}}."""
    t_all = time.time()
    style = style if style in templates.STYLES else "ieee"
    pages = templates.clamp_pages(pages) if pages else None
    urls = urls or []
    yield _ev("start", topic=topic, mode=mode, style=style, style_label=templates.STYLES[style]["label"],
              models=router.status())

    yield _ev("step", id="resources", status="start", label="Checking server resources")
    snap = guard.check()
    yield _ev("step", id="resources", status="done", detail=snap)

    # ---- sources
    chunks, source_rows = [], []
    if urls:
        yield _ev("step", id="sources", status="start", label=f"Reading {min(len(urls), config.WEB_MAX_URLS)} source(s)", urls=urls[: config.WEB_MAX_URLS])
        for page in iter_pages(urls):
            cs, row = page_to_chunks(page)
            chunks += cs
            source_rows.append(row)
            yield _ev("source", **row)
        yield _ev("step", id="sources", status="done", detail=dict(ok=sum(r["ok"] for r in source_rows), chunks=len(chunks)))
    source_list = []
    for row in source_rows:
        if row["ok"]:
            source_list.append(dict(n=len(source_list) + 1, title=row.get("title") or row["url"], url=row["url"]))

    # ---- sizing
    yield _ev("step", id="sizing", status="start", label="Deciding title, length and keywords")
    size = size_document(topic, data, len(source_list), style, pages, chunks)
    yield _ev("step", id="sizing", status="done", detail=size)
    pages = size["pages"]

    # ---- figures (computed from the user's own numbers, never invented); they take page space, so plan them first
    figures, fact_lines = charts.build_figures(data, topic)

    # ---- outline
    roles = templates.roles_for(style, pages)
    budgets = templates.word_budgets(style, pages, roles, len(figures))
    yield _ev("step", id="outline", status="start", label=f"Planning the structure ({len(roles)} sections, about {pages} page(s))")
    outline, omd = make_outline(topic, size["title"], style, roles, budgets, data, chunks)
    yield _ev("step", id="outline", status="done", detail=dict(sections=outline, **omd))

    yield _ev("step", id="figures", status="done",
              label="Figures", detail=dict(count=len(figures), note=("Built from the numbers you supplied" if figures
                                                                      else "No numeric series in your data, so no chart is needed")))

    corpus = "\n".join([topic, data, "\n".join(fact_lines)] + [c["text"] for c in chunks])
    ctx = dict(topic=topic, title=size["title"], data=data, style=style, source_list=source_list, figures=figures,
               corpus=corpus, math=size.get("math", False))
    headings = [o["heading"] for o in outline]

    # ---- sections in parallel; the big model polishes finished sections in the background
    polish_roles = {"balanced": {"intro", "conclusion"}, "quality": {o["role"] for o in outline}}.get(mode, set())
    yield _ev("step", id="sections", status="start", label=f"Writing {len(outline)} sections in parallel")
    q: queue.Queue = queue.Queue()
    gate = threading.Semaphore(config.MAX_PARALLEL_SECTIONS)          # at most N sections written at once
    pool = ThreadPoolExecutor(max_workers=config.MAX_PARALLEL_SECTIONS + config.MAX_QUALITY_INFLIGHT)
    pending = 0

    def submit(key, job):
        nonlocal pending
        pending += 1

        def run():
            try:
                q.put(("done", key, job()))
            except Exception as e:  # noqa: BLE001 - reported to the UI as a failure event
                q.put(("fail", key, e))
        pool.submit(run)

    def section_job(i, spec):
        def job():
            with gate:
                q.put(("start", ("sec", i), None))
                return write_section(ctx, spec, headings, chunks, fact_lines)
        return job

    def polish_job(i, text):
        def job():
            q.put(("start", ("pol", i), None))
            return polish(text, outline[i]["heading"])
        return job

    sections = [None] * len(outline)
    failures, polished_count = 0, 0
    try:
        for i, spec in enumerate(outline):
            submit(("sec", i), section_job(i, spec))
        while pending:
            kind, (typ, i), val = q.get()
            if kind != "start":
                pending -= 1
            if typ == "sec":
                if kind == "start":
                    yield _ev("section", index=i, status="start", heading=outline[i]["heading"], role=outline[i]["role"],
                              target_words=outline[i]["target_words"])
                elif kind == "done":
                    sections[i] = val
                    yield _ev("section", index=i, status="done", heading=val["heading"], tier=val["tier"], url=val["url"],
                              ms=val["ms"], words=val["words"], target_words=outline[i]["target_words"],
                              expanded=val["expanded"], fallbacks=val["fallbacks"], preview=val["text"][:220],
                              unverified=val["unverified"])
                    if outline[i]["role"] in polish_roles and val["text"]:
                        if not polished_count:
                            yield _ev("step", id="polish", status="start", label="Polishing key parts with the larger model (in the background)")
                        polished_count += 1
                        submit(("pol", i), polish_job(i, val["text"]))
                else:
                    failures += 1
                    sections[i] = dict(heading=outline[i]["heading"], role=outline[i]["role"], text="", words=0, tier=None,
                                       url=None, ms=0, fallbacks=[], expanded=False, cites=[], unverified=[], failed=str(val)[:200])
                    yield _ev("section", index=i, status="failed", heading=outline[i]["heading"], error=str(val)[:200])
            else:  # background polish of a finished section
                name = outline[i]["heading"]
                if kind == "start":
                    yield _ev("polish", status="start", name=name)
                elif kind == "done":
                    if val["text"]:
                        sections[i]["text"] = _clean_citations(val["text"], len(source_list))
                        sections[i]["words"] = _words(sections[i]["text"])
                        sections[i]["tier"], sections[i]["polished"] = val["tier"], True
                        sections[i]["unverified"] = ungrounded_numbers(sections[i]["text"], corpus)
                    yield _ev("polish", status="done", name=name, tier=val["tier"], url=val["url"], ms=val["ms"],
                              unverified=sections[i]["unverified"])
                else:
                    polished_count -= 1
                    yield _ev("polish", status="failed", name=name, error=str(val)[:160])  # the fast draft stays
    finally:
        pool.shutdown(wait=False)
    if failures == len(outline):
        raise NoModelAvailable("every section failed; check that the models are running")
    yield _ev("step", id="sections", status="done", detail=dict(failed=failures))

    # ---- abstract (needs the finished sections)
    yield _ev("step", id="abstract", status="start", label=f"Writing the {templates.STYLES[style]['abstract_label'].lower()}")
    ab = write_abstract(ctx, [s for s in sections if s["text"]])
    yield _ev("step", id="abstract", status="done", detail=dict(tier=ab["tier"], url=ab["url"], ms=ab["ms"], words=_words(ab["text"])))
    abstract = ab["text"]

    # ---- the abstract is the most visible part, so the larger model polishes it last (sections were
    #      already polished in the background while the others were still being written)
    if mode in ("balanced", "quality"):
        yield _ev("polish", status="start", name=templates.STYLES[style]["abstract_label"])
        try:
            pa = polish(abstract, "abstract")
            abstract = pa["text"] or abstract
            yield _ev("polish", status="done", name=templates.STYLES[style]["abstract_label"], tier=pa["tier"], url=pa["url"], ms=pa["ms"])
        except Exception as e:  # noqa: BLE001 - the fast draft stays
            yield _ev("polish", status="failed", name=templates.STYLES[style]["abstract_label"], error=str(e)[:160])
        yield _ev("step", id="polish", status="done", detail=dict(parts=polished_count + 1))

    # ---- references: only sources that were really fetched; never invented
    today = datetime.date.today()
    references = [dict(n=s["n"], title=s["title"], url=s["url"], accessed=today.strftime("%b. %d, %Y")) for s in source_list]
    yield _ev("step", id="references", status="done",
              label="References", detail=dict(count=len(references),
                                              note="Only sources that were actually read are listed" if references else "No sources supplied, so no reference list"))

    abstract_unverified = ungrounded_numbers(abstract, corpus)
    numbered = []
    for i, s in enumerate(sections):
        numbered.append({**s, "number": templates.number_label(style, i + 1) if style != "article" else ""})

    tiers: dict[str, int] = {}
    for s in sections:
        if s["tier"]:
            tiers[s["tier"]] = tiers.get(s["tier"], 0) + 1
    result = dict(
        title=size["title"], style=style, style_label=templates.STYLES[style]["label"], pages_target=pages,
        abstract_label=templates.STYLES[style]["abstract_label"], abstract=abstract, abstract_unverified=abstract_unverified,
        keywords=size["keywords"] if templates.STYLES[style]["has_keywords"] else [],
        sections=numbered, figures=figures, references=references, sources=source_rows,
        plan_tier=size["tier"], numbering=templates.STYLES[style]["numbering"],
        stats=dict(ms=int((time.time() - t_all) * 1000), words=sum(s["words"] for s in sections) + _words(abstract),
                   tiers=tiers, failed_sections=failures,
                   unverified_numbers=sum(len(s["unverified"]) for s in sections) + len(abstract_unverified)),
    )
    yield _ev("done", result=result)


def generate(topic: str, data: str = "", urls: list[str] | None = None, mode: str = "balanced",
             style: str = "ieee", pages: int | None = None) -> dict:
    """Blocking wrapper: returns the final result (errors propagate as exceptions)."""
    result = None
    for ev in generate_stream(topic, data, urls, mode, style, pages):
        if ev["type"] == "done":
            result = ev["result"]
    return result
