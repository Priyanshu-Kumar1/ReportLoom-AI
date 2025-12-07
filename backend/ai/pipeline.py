"""Plan -> parallel write -> (optional) quality polish.

Latency strategy (Gemma is slow, so it is NOT on the critical path):
  1. planner     : fast tier, tiny JSON outline
  2. sections    : fast tier, N in parallel, each grounded on retrieved web chunks
  3. polish      : quality tier, one short pass, only in mode="quality"
Every step falls back to the other tier if its own tier is down.
"""
import json
import re
from concurrent.futures import ThreadPoolExecutor

from . import config, guard
from .router import router
from .web import read_sources, top_chunks

PLAN_SYS = (
    "You plan documents. Reply with ONLY JSON: "
    '{"title": str, "sections": [{"heading": str, "goal": str}]}. '
    "3 to 6 sections, no extra text."
)
WRITE_SYS = (
    "You write one section of a document. Write clear, factual prose in 1-3 short paragraphs. "
    "Use ONLY the given notes and facts for specifics; if they lack data, stay general and do not invent numbers. "
    "Do not repeat the heading."
)


def _json_from(text: str) -> dict | None:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def make_plan(topic: str, data: str, chunks: list[dict]) -> tuple[dict, str]:
    ctx = "\n".join(c["text"][:300] for c in top_chunks(topic, chunks, 3))
    user = f"Topic: {topic}\nUser data: {data[:1500]}\nSource notes:\n{ctx}"
    text, tier = router.chat(
        [{"role": "system", "content": PLAN_SYS}, {"role": "user", "content": user}],
        prefer="fast", max_tokens=400, temperature=0.2,
    )
    plan = _json_from(text)
    if not plan or not plan.get("sections"):  # small models sometimes slip: fall back to a sane outline
        plan = {
            "title": topic,
            "sections": [{"heading": h, "goal": h} for h in ("Overview", "Key points", "Analysis", "Conclusion")],
        }
    plan["sections"] = plan["sections"][:6]
    return plan, tier


def write_section(topic: str, data: str, section: dict, chunks: list[dict]) -> dict:
    hits = top_chunks(f"{topic} {section['heading']} {section.get('goal', '')}", chunks)
    notes = "\n---\n".join(h["text"] for h in hits) or "(no web notes)"
    user = (
        f"Document topic: {topic}\nSection: {section['heading']}\nGoal: {section.get('goal', '')}\n"
        f"User data: {data[:1500]}\nNotes:\n{notes}"
    )
    text, tier = router.chat(
        [{"role": "system", "content": WRITE_SYS}, {"role": "user", "content": user}],
        prefer="fast", max_tokens=450, temperature=0.5,
    )
    return {"heading": section["heading"], "text": text, "tier": tier, "sources": sorted({h["source"] for h in hits})}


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
