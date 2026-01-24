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
    return dict(title=str(j.get("title") or topic).strip()[:160], pages=pages, keywords=kws,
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
    return out, dict(tier=r["tier"], url=r["url"], ms=r["ms"])


    if mode in ("balanced", "quality"):
        targets = range(len(sections)) if mode == "quality" else {0, len(sections) - 1}
        for i in targets:
            try:
                sections[i]["text"], sections[i]["tier"] = polish(sections[i]["heading"], sections[i]["text"])
            except Exception:  # polish is optional; keep the fast draft
                pass
    return {"title": plan.get("title", topic), "plan_tier": plan_tier, "sections": sections, "sources": source_report}
