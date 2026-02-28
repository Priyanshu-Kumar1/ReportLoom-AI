"""Document templates (IEEE-style paper, report, article) and page-length planning.

A template is a list of ROLES. Each role has a default heading, a writing brief for the model
and a share of the word budget. The planner only fills in topic-specific headings and points,
so required sections can never go missing.
"""

WORDS_PER_PAGE = 470  # at 14px Times on A4/Letter with normal margins
ABSTRACT_WORDS = 170

ROLES = {
    "intro": dict(heading="Introduction", weight=15, brief=(
        "Open with the context and why the topic matters, state the problem or question, give the "
        "motivation and objectives, and end by outlining how the rest of the document is organised.")),
    "background": dict(heading="Background and Related Work", weight=13, brief=(
        "Explain the key concepts, definitions and prior work a reader needs. Compare viewpoints and "
        "identify the gap or need this document addresses.")),
    "method": dict(heading="Methodology", weight=16, brief=(
        "Describe the approach step by step: data or sources used, how they were analysed, assumptions "
        "and limitations. Be concrete and reproducible.")),
    "results": dict(heading="Results and Analysis", weight=20, brief=(
        "Present the main findings with specifics. Interpret numbers and trends, refer to figures and "
        "tables by number (for example 'Fig. 1') when they exist, and explain what the evidence shows.")),
    "discussion": dict(heading="Discussion", weight=16, brief=(
        "Interpret the findings: what they mean, how they compare with expectations or other work, "
        "benefits, risks, trade-offs and limitations.")),
    "implications": dict(heading="Implications and Recommendations", weight=12, brief=(
        "Spell out practical implications and clear, actionable recommendations for the intended audience.")),
    "future": dict(heading="Future Work", weight=8, brief=(
        "Describe open problems and concrete next steps for research or implementation.")),
    "conclusion": dict(heading="Conclusion", weight=10, brief=(
        "Summarise the main points and findings in fresh wording, state the overall takeaway and close "
        "with the significance. Do not introduce new facts.")),
    "body": dict(heading="Overview", weight=18, brief=(
        "Develop this part of the article in depth with explanation, specifics and examples.")),
    "summary": dict(heading="Executive Summary", weight=0, brief="(handled as the abstract)"),
    "findings": dict(heading="Key Findings", weight=20, brief=(
        "State the key findings clearly and in order of importance, each supported by specifics.")),
}

_IEEE = {
    1: ["intro", "discussion", "conclusion"],
    2: ["intro", "background", "discussion", "conclusion"],
    3: ["intro", "background", "method", "results", "conclusion"],
    4: ["intro", "background", "method", "results", "discussion", "conclusion"],
    5: ["intro", "background", "method", "results", "discussion", "implications", "conclusion"],
    6: ["intro", "background", "method", "results", "discussion", "implications", "future", "conclusion"],
}
_REPORT = {
    1: ["intro", "findings", "conclusion"],
    2: ["intro", "background", "findings", "conclusion"],
    3: ["intro", "background", "findings", "discussion", "implications", "conclusion"],
    4: ["intro", "background", "method", "findings", "discussion", "implications", "conclusion"],
    5: ["intro", "background", "method", "findings", "discussion", "implications", "future", "conclusion"],
    6: ["intro", "background", "method", "findings", "results", "discussion", "implications", "future", "conclusion"],
}
_ARTICLE = {
    1: ["intro", "body", "conclusion"],
    2: ["intro", "body", "body", "conclusion"],
    3: ["intro", "body", "body", "body", "conclusion"],
    4: ["intro", "body", "body", "body", "discussion", "conclusion"],
    5: ["intro", "background", "body", "body", "body", "discussion", "conclusion"],
    6: ["intro", "background", "body", "body", "body", "body", "discussion", "conclusion"],
}
STYLES = {
    "ieee": dict(label="IEEE-style paper", roles=_IEEE, numbering="roman",
                 abstract_label="Abstract", has_keywords=True),
    "report": dict(label="Report", roles=_REPORT, numbering="arabic",
                   abstract_label="Executive Summary", has_keywords=False),
    "article": dict(label="Article", roles=_ARTICLE, numbering="none",
                    abstract_label="Summary", has_keywords=False),
}


def clamp_pages(n) -> int:
    try:
        return max(1, min(6, int(n)))
    except (TypeError, ValueError):
        return 3


def heuristic_pages(topic: str, data: str, n_sources: int) -> int:
    """Fallback when the model gives no usable size."""
    score = 2
    score += len(topic.split()) > 6
    score += len(data) > 1200
    score += n_sources >= 2
    score += len(data) > 4000
    return clamp_pages(score)


def roles_for(style: str, pages: int) -> list[str]:
    return STYLES[style]["roles"][clamp_pages(pages)]


def number_label(style: str, idx: int) -> str:
    mode = STYLES[style]["numbering"]
    if mode == "roman":
        out, n = "", idx
        for val, sym in ((10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
            while n >= val:
                out += sym
                n -= val
        return out
    return str(idx) if mode == "arabic" else ""


FIGURE_WORDS = 150  # a chart with its caption takes about this much page space


def word_budgets(style: str, pages: int, roles: list[str], n_figures: int = 0) -> list[int]:
    """Split the page budget across sections by role weight (the abstract and figures are budgeted separately)."""
    total = max(200, pages * WORDS_PER_PAGE - ABSTRACT_WORDS - 40 - FIGURE_WORDS * n_figures)
    weights = [ROLES[r]["weight"] or 10 for r in roles]
    s = sum(weights)
    return [max(70, round(total * w / s / 10) * 10) for w in weights]
