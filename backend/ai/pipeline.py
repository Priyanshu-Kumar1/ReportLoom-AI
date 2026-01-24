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
    '{"title": str, "pages": int, "keywords": [str]}. '
    "pages: 1-2 for narrow or simple topics, 3-4 for typical topics, 5-6 for broad or technical topics or "
    "when a lot of source material or data is supplied. keywords: 4-6 index terms. title: specific and professional."
)
OUTLINE_SYS = (
    "You are a technical editor outlining a document. Reply with ONLY JSON: "
    '{"sections": [{"heading": str, "points": [str]}]}. Return exactly the requested number of sections in '
    "the requested order. Each section gets 3-4 specific points that it must cover. Keep standard names for "
    "Introduction and Conclusion; make other headings specific to the topic."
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


def polish(heading: str, text: str) -> tuple[str, str]:
    out, tier = router.chat(
        [
            {"role": "system", "content": "Improve clarity and flow. Keep all facts. Return only the revised text."},
            {"role": "user", "content": text},
        ],
        prefer="quality", max_tokens=600, temperature=0.3,
    )
    return out, tier


def generate(topic: str, data: str = "", urls: list[str] | None = None, mode: str = "balanced") -> dict:
    """mode: fast (no polish) | balanced (fast + polish intro/conclusion) | quality (polish everything)."""
    guard.check()
    chunks, source_report = read_sources(urls or []) if urls else ([], [])
    plan, plan_tier = make_plan(topic, data, chunks)

    with ThreadPoolExecutor(max_workers=config.MAX_PARALLEL_SECTIONS) as ex:
        sections = list(ex.map(lambda s: write_section(topic, data, s, chunks), plan["sections"]))

    if mode in ("balanced", "quality"):
        targets = range(len(sections)) if mode == "quality" else {0, len(sections) - 1}
        for i in targets:
            try:
                sections[i]["text"], sections[i]["tier"] = polish(sections[i]["heading"], sections[i]["text"])
            except Exception:  # polish is optional; keep the fast draft
                pass
    return {"title": plan.get("title", topic), "plan_tier": plan_tier, "sections": sections, "sources": source_report}
