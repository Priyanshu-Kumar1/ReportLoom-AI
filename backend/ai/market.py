"""Market data computed in code (never invented by the language model).

Exchange rates come from the European Central Bank reference rates via the free Frankfurter API.
Statistics and the short projection are deterministic: a linear trend over the recent weeks with an
80% band. The projection is a statistical extrapolation of past data, not a forecast by the model and
not financial advice; the document says so wherever it appears.
"""
import datetime
import re
from collections import OrderedDict

import numpy as np
import requests

API = "https://api.frankfurter.dev/v1"
HEADERS = {"User-Agent": "ReportLoom/1.0 (document research)"}
TIMEOUT = 12

# Currencies published by the ECB / Frankfurter
CURRENCIES = {
    "AUD", "BGN", "BRL", "CAD", "CHF", "CNY", "CZK", "DKK", "EUR", "GBP", "HKD", "HUF", "IDR", "ILS", "INR", "ISK",
    "JPY", "KRW", "MXN", "MYR", "NOK", "NZD", "PHP", "PLN", "RON", "SEK", "SGD", "THB", "TRY", "USD", "ZAR",
}
_WORDS = {"rupee": "INR", "rupees": "INR", "dollar": "USD", "dollars": "USD", "euro": "EUR", "euros": "EUR",
          "pound": "GBP", "sterling": "GBP", "yen": "JPY", "yuan": "CNY", "renminbi": "CNY", "franc": "CHF",
          "loonie": "CAD", "won": "KRW", "baht": "THB", "ringgit": "MYR", "rand": "ZAR", "lira": "TRY", "peso": "MXN"}
# Market convention: the price of one unit of the first currency, so these come first when quoting a pair
_BASE_ORDER = ["EUR", "GBP", "AUD", "NZD", "USD", "CAD", "CHF", "JPY"]


NAMES = {"USD": "United States dollar", "EUR": "Euro", "GBP": "Pound sterling", "INR": "Indian rupee", "JPY": "Japanese yen",
         "CNY": "Renminbi", "AUD": "Australian dollar", "CAD": "Canadian dollar", "CHF": "Swiss franc", "NZD": "New Zealand dollar",
         "SGD": "Singapore dollar", "HKD": "Hong Kong dollar", "KRW": "South Korean won", "ZAR": "South African rand",
         "TRY": "Turkish lira", "MXN": "Mexican peso", "BRL": "Brazilian real", "THB": "Thai baht", "MYR": "Malaysian ringgit"}


def name(code: str) -> str:
    return NAMES.get(code, code)


def detect_pair(text: str) -> tuple[str, str] | None:
    """Find a currency pair in free text: 'INR vs USD', 'USD/INR', 'rupee against the dollar'..."""
    t = text or ""
    m = re.search(r"\b([A-Za-z]{3})\s*(?:vs\.?|versus|/|-|to|against|and|&)\s*([A-Za-z]{3})\b", t)
    if m:
        a, b = m.group(1).upper(), m.group(2).upper()
        if a in CURRENCIES and b in CURRENCIES and a != b:
            return _order(a, b)
    found = []
    for w in re.findall(r"[A-Za-z]+", t.lower()):
        code = _WORDS.get(w) or (w.upper() if w.upper() in CURRENCIES and len(w) == 3 else None)
        if code and code not in found:
            found.append(code)
    if len(found) >= 2:
        return _order(found[0], found[1])
    return None


def _order(a: str, b: str) -> tuple[str, str]:
    ia = _BASE_ORDER.index(a) if a in _BASE_ORDER else 99
    ib = _BASE_ORDER.index(b) if b in _BASE_ORDER else 99
    return (a, b) if ia <= ib else (b, a)


def today() -> datetime.date:
    return datetime.date.today()


def _weekly(daily: "OrderedDict[str, float]") -> list[tuple[str, float]]:
    """Last observation of each ISO week."""
    weeks: "OrderedDict[tuple, tuple]" = OrderedDict()
    for d, v in daily.items():
        y, w, _ = datetime.date.fromisoformat(d).isocalendar()
        weeks[(y, w)] = (d, v)
    return list(weeks.values())


def fetch_fx(base: str, quote: str, days: int = 400, period: tuple | None = None) -> dict | None:
    """Daily ECB reference rates for the last `days` days, or for the user's period (from, to) when given.
    None when the service is unreachable."""
    end = today()
    start = end - datetime.timedelta(days=days)
    if period and period[0]:
        try:
            start = datetime.date.fromisoformat(period[0])
            if period[1]:
                end = min(end, datetime.date.fromisoformat(period[1]))
        except ValueError:
            pass
        if (end - start).days < 45:                 # too few points for statistics: widen the window backwards
            start = end - datetime.timedelta(days=45)
    url = f"{API}/{start.isoformat()}..{end.isoformat()}"
    try:
        r = requests.get(url, params={"base": base, "symbols": quote}, headers=HEADERS, timeout=TIMEOUT)
        r.raise_for_status()
        rates = r.json().get("rates") or {}
    except (requests.RequestException, ValueError):
        return None
    daily = OrderedDict((d, float(v[quote])) for d, v in sorted(rates.items()) if quote in v)
    if len(daily) < 20:
        return None
    weekly = _weekly(daily)
    last_d, last_v = list(daily.items())[-1]
    return dict(base=base, quote=quote, daily=daily, weekly=weekly, latest=last_v, as_of=last_d,
                url=f"{API}/latest?base={base}&symbols={quote}", retrieved=end.isoformat())


def _pct(a: float, b: float) -> float:
    return (b - a) / a * 100 if a else 0.0


def analyze(fx: dict) -> list[str]:
    """Deterministic facts the writers may quote."""
    daily = fx["daily"]
    dates, vals = list(daily.keys()), list(daily.values())
    cur, pair = vals[-1], f"{fx['base']}/{fx['quote']}"
    out = [f"{pair} reference rate on {fx['as_of']}: {cur:.4g} {fx['quote']} per 1 {fx['base']} (ECB via Frankfurter)."]
    last = datetime.date.fromisoformat(dates[-1])

    def at(days_back: int):
        target = (last - datetime.timedelta(days=days_back)).isoformat()
        cand = [d for d in dates if d <= target]
        return (cand[-1], daily[cand[-1]]) if cand else None
    for label, n in (("1 week", 7), ("1 month", 30), ("3 months", 91), ("1 year", 365)):
        ref = at(n)
        if ref:
            out.append(f"Change over {label}: {_pct(ref[1], cur):+.2f}% (from {ref[1]:.4g} on {ref[0]}).")
    i_hi, i_lo = int(np.argmax(vals)), int(np.argmin(vals))
    out.append(f"Range over the period: low {vals[i_lo]:.4g} on {dates[i_lo]}, high {vals[i_hi]:.4g} on {dates[i_hi]}.")
    wk = [v for _, v in fx["weekly"]]
    if len(wk) > 8:
        ch = np.diff(wk) / np.array(wk[:-1]) * 100
        out.append(f"Weekly volatility (std of weekly % change): {float(np.std(ch)):.2f}%.")
        k = float(np.polyfit(range(len(wk[-26:])), wk[-26:], 1)[0])
        out.append(f"Trend over the last 26 weeks: {'rising' if k > 0 else 'falling'} by about {abs(k):.3g} per week.")
    return out


def project(fx: dict, ahead: int = 8, window: int = 26) -> dict | None:
    """Linear-trend projection with an 80% band, on weekly data. Statistical extrapolation only."""
    wk = fx["weekly"][-window:]
    if len(wk) < 10:
        return None
    y = np.array([v for _, v in wk])
    x = np.arange(len(y))
    k, b = np.polyfit(x, y, 1)
    resid = y - (k * x + b)
    sd = float(np.std(resid, ddof=2)) if len(y) > 2 else float(np.std(resid))
    last = datetime.date.fromisoformat(wk[-1][0])
    labels, vals, lo, hi = [], [], [], []
    for h in range(1, ahead + 1):
        t = len(y) - 1 + h
        mid = k * t + b
        band = 1.2816 * sd * np.sqrt(1 + 1 / len(y) + (t - x.mean()) ** 2 / np.sum((x - x.mean()) ** 2))
        labels.append((last + datetime.timedelta(weeks=h)).isoformat())
        vals.append(round(float(mid), 4)); lo.append(round(float(mid - band), 4)); hi.append(round(float(mid + band), 4))
    return dict(labels=labels, values=vals, lo=lo, hi=hi, fit_weeks=len(wk),
                method=f"linear trend fitted on the last {len(wk)} weeks, 80% band")


def figure(fx: dict, fc: dict | None, fig_id: int) -> dict:
    pair = f"{fx['base']}/{fx['quote']}"
    wk = fx["weekly"]
    first, last = wk[0][0], wk[-1][0]
    cap = (f"Fig. {fig_id}. {pair} ECB reference rate, weekly, {first} to {last} (source: Frankfurter / ECB)"
           + (f", with an {len(fc['values'])}-week linear-trend projection and 80% band (dashed; a statistical extrapolation "
              "of past data, not a prediction by the model and not financial advice)." if fc else "."))
    return dict(id=fig_id, type="line", title=f"{pair} reference rate", caption=cap, labels=[d for d, _ in wk],
                values=[round(v, 4) for _, v in wk], unit="", series_name=f"{pair} ({fx['quote']} per {fx['base']})", forecast=fc)


def projection_line(fx: dict, fc: dict, prefix: str = "") -> str:
    """One unambiguous sentence: how far ahead the projection goes, how it was fitted, and what it says."""
    n = len(fc["values"])
    pair = f"{fx['base']}/{fx['quote']}"
    return (f"{prefix}Statistical projection of {pair} for the next {n} weeks (fitted on the {fc['fit_weeks']} most recent weekly values; "
            f"a linear-trend extrapolation, not a model forecast): " +
            ", ".join(f"{d}: {v:.4g} (80% band {a:.4g} to {b:.4g})" for d, v, a, b in zip(fc["labels"], fc["values"], fc["lo"], fc["hi"])) + ".")


def fact_lines(fx: dict, fc: dict | None, fig_id: int) -> list[str]:
    lines = [f"Fig. {fig_id} - {x}" for x in analyze(fx)]
    if fc:
        lines.append(projection_line(fx, fc, prefix=f"Fig. {fig_id} - "))
    return lines
