"""Figures computed in code from the USER'S OWN numbers. The language model never invents chart data.

  parse_series(text)  -> numeric series found in the user's data (label/value lines or CSV)
  facts(series)       -> deterministic statistics the writer may quote (min, max, change, CAGR, trend)
  forecast(series)    -> optional linear-trend projection for year-labelled series, clearly flagged
"""
import csv
import io
import re

import numpy as np

_PAIR = re.compile(
    r"^\s*([A-Za-z0-9][A-Za-z0-9 .\-/()%'’&]{0,40}?)\s*[:=,\t\-–]\s*(-?\d[\d,]*\.?\d*)\s*(%|[A-Za-z]{0,6})\s*$"
)
_YEAR = re.compile(r"^(19|20)\d{2}$")
MAX_POINTS = 30


def _num(s: str) -> float:
    return float(s.replace(",", ""))


def _clean_name(raw: str) -> str:
    """'year,solar_gw' (a CSV header) -> 'solar (GW)'; plain sentences are left as they are."""
    if "," in raw and len(raw) < 60:
        raw = raw.split(",")[-1].strip()
        raw = raw.replace("_", " ").strip()
        parts = raw.split()
        if len(parts) > 1 and len(parts[-1]) <= 3 and parts[-1].isalpha():
            raw = " ".join(parts[:-1]) + f" ({parts[-1].upper()})"
    return raw


def _from_pairs(text: str):
    labels, values, unit, name = [], [], "", ""
    last_text = ""
    for line in text.splitlines():
        m = _PAIR.match(line)
        if m:
            if not values:
                name = last_text  # the line just above the first number names the series
            labels.append(m.group(1).strip())
            values.append(_num(m.group(2)))
            unit = unit or m.group(3)
        elif line.strip() and not line.lstrip().startswith("["):      # skip "[File: x.csv]" / "[Sheet: y]" markers
            last_text = _clean_name(line.strip().rstrip(":").strip())
    if len(values) >= 3:
        # "Installed capacity in GW" -> name "Installed capacity (GW)", unit "GW"
        u = re.search(r"\b(?:in|\()\s*([A-Za-z%$€₹/]{1,8})\)?$", name)
        if u and not unit:
            unit = u.group(1)
            name = re.sub(r"\s*(?:in\s+[A-Za-z%$€₹/]{1,8}|\([A-Za-z%$€₹/]{1,8}\))$", "", name).strip() + f" ({unit})"
        return [dict(name=(name or "Value")[:60], labels=labels[:MAX_POINTS], values=values[:MAX_POINTS], unit=unit if unit == "%" else "")]
    return []


def _from_csv(text: str):
    lines = [l for l in text.splitlines() if l.strip()]
    if len(lines) < 4 or lines[0].count(",") < 1:
        return []
    try:
        rows = list(csv.reader(io.StringIO("\n".join(lines))))
    except csv.Error:
        return []
    head, body = rows[0], rows[1:]
    if len({len(r) for r in body}) != 1 or len(body[0]) != len(head):
        return []
    out = []
    for c in range(1, len(head)):
        try:
            vals = [_num(r[c]) for r in body]
        except ValueError:
            continue
        out.append(dict(name=head[c].strip() or f"Series {c}", labels=[r[0].strip() for r in body][:MAX_POINTS],
                        values=vals[:MAX_POINTS], unit=""))
    return out[:3]


def parse_series(text: str) -> list[dict]:
    text = text or ""
    return _from_csv(text) or _from_pairs(text)


def _is_years(labels) -> bool:
    return all(_YEAR.match(l) for l in labels) and all(
        int(b) - int(a) == 1 for a, b in zip(labels, labels[1:])
    )


def facts(s: dict) -> list[str]:
    v, l = s["values"], s["labels"]
    u = s.get("unit", "")
    i_min, i_max = int(np.argmin(v)), int(np.argmax(v))
    out = [
        f"{s['name']}: {len(v)} data points from {l[0]} to {l[-1]}.",
        f"Lowest: {v[i_min]:g}{u} ({l[i_min]}); highest: {v[i_max]:g}{u} ({l[i_max]}).",
        f"Started at {v[0]:g}{u} and ended at {v[-1]:g}{u}.",
    ]
    if v[0] != 0:
        out.append(f"Overall change: {(v[-1] - v[0]) / abs(v[0]) * 100:+.1f}%.")
    if _is_years(l) and v[0] > 0 and v[-1] > 0 and len(v) > 2:
        cagr = ((v[-1] / v[0]) ** (1 / (len(v) - 1)) - 1) * 100
        out.append(f"Compound annual growth rate: {cagr:.1f}% per year.")
    slope = float(np.polyfit(range(len(v)), v, 1)[0])
    out.append(f"Linear trend: {'rising' if slope > 0 else 'falling' if slope < 0 else 'flat'} by about {abs(slope):.3g} per step.")
    return out


def forecast(s: dict, ahead: int = 3) -> dict | None:
    """Linear-trend projection, only for consecutive-year series with enough points."""
    if len(s["values"]) < 4 or not _is_years(s["labels"]):
        return None
    x = np.arange(len(s["values"]))
    k, b = np.polyfit(x, s["values"], 1)
    last = int(s["labels"][-1])
    xs = np.arange(len(x), len(x) + ahead)
    return dict(labels=[str(last + i + 1) for i in range(ahead)], values=[round(float(k * t + b), 2) for t in xs])


def build_figures(data_text: str, topic: str, max_figures: int = 2) -> tuple[list[dict], list[str]]:
    """Returns (figures, fact lines for the writer). Empty when the user gave no numeric series."""
    series = parse_series(data_text)
    figures, fact_lines = [], []
    for n, s in enumerate(series[:max_figures], 1):
        kind = "line" if _is_years(s["labels"]) or len(s["values"]) > 8 else "bar"
        fc = forecast(s)
        unit = s.get("unit", "")
        title = f"{s['name']} over {s['labels'][0]}–{s['labels'][-1]}" if kind == "line" else f"{s['name']} by category"
        cap = f"Fig. {n}. {title}" + (f" with a {len(fc['values'])}-step linear-trend projection (dashed; a statistical extrapolation of the supplied data, not a prediction by the model)." if fc else ".")
        figures.append(dict(id=n, type=kind, title=title, caption=cap, labels=s["labels"], values=s["values"],
                            unit=unit, series_name=s["name"], forecast=fc))
        fact_lines += [f"Fig. {n} - " + f for f in facts(s)]
        if fc:
            fact_lines.append(f"Fig. {n} projection (linear trend, supplied data only): " +
                              ", ".join(f"{a}: {b:g}" for a, b in zip(fc["labels"], fc["values"])) + ".")
    return figures, fact_lines
