"""Tiered model router.

fast tier    -> lightweight models, tried first for latency-sensitive work.
quality tier -> Gemma, slower; used for polish and as the fallback.

If every endpoint of a tier is down the router falls through to the other tier,
so the app degrades to "slower" instead of "broken".
"""
import itertools
import logging
import threading
import time

import requests

from . import config


class NoModelAvailable(Exception):
    pass


log = logging.getLogger(__name__)


class Endpoint:
    """One model server. `url` is private to the backend; clients only ever see `label` (fast-1, quality-1 ...)."""

    def __init__(self, url: str, tier: str, label: str | None = None):
        self.url = url
        self.tier = tier
        self.label = label or tier
        self._ok = None
        self._checked = 0.0
        self._lock = threading.Lock()
        self.latency_ms = None

    @property
    def remote(self) -> bool:
        """A hosted API (https) rather than a llama.cpp server on this machine."""
        return self.url.startswith("https://")

    def healthy(self, force: bool = False) -> bool:
        now = time.time()
        if self.remote:
            # a hosted API has no /health; trust it unless it failed a moment ago
            with self._lock:
                down = self._ok is False and now - self._checked < config.HEALTH_TTL
            return bool(config.API_KEY) and not down
        with self._lock:
            if not force and self._ok is not None and now - self._checked < config.HEALTH_TTL:
                return self._ok
        ok, t0 = False, time.time()
        try:
            r = requests.get(f"{self.url}/health", timeout=3)
            ok = r.status_code == 200
        except requests.RequestException:
            ok = False
        with self._lock:
            self._ok, self._checked = ok, time.time()
            self.latency_ms = int((time.time() - t0) * 1000) if ok else None
        return ok

    def mark_down(self):
        with self._lock:
            self._ok, self._checked = False, time.time()


class ModelRouter:
    def __init__(self):
        self.fast = [Endpoint(u, "fast", f"fast-{i}") for i, u in enumerate(config.FAST_URLS, 1)]
        self.quality = [Endpoint(u, "quality", f"quality-{i}") for i, u in enumerate(config.QUALITY_URLS, 1)]
        # one round-robin counter per tier: a shared counter made every call hit the same fast endpoint
        self._rr = {"fast": itertools.count(), "quality": itertools.count()}
        self._quality_slots = threading.BoundedSemaphore(config.MAX_QUALITY_INFLIGHT)

    # ---- selection ----
    def _order(self, prefer: str) -> list[Endpoint]:
        first, second = (self.fast, self.quality) if prefer == "fast" else (self.quality, self.fast)
        out = []
        for group in (first, second):
            live = [e for e in group if e.healthy()]
            if live:
                k = next(self._rr[live[0].tier]) % len(live)  # round-robin across live endpoints of this tier
                live = live[k:] + live[:k]
            out.extend(live)
        return out

    def status(self) -> dict:
        def row(e):
            return {"label": e.label, "tier": e.tier, "up": e.healthy(force=True), "latency_ms": e.latency_ms}

        return {"fast": [row(e) for e in self.fast], "quality": [row(e) for e in self.quality]}

    # ---- calls ----
    def _post(self, ep: Endpoint, path: str, payload: dict) -> dict:
        timeout = config.FAST_TIMEOUT if ep.tier == "fast" else config.QUALITY_TIMEOUT
        headers, tries = {}, 1
        if ep.remote:
            headers["Authorization"] = f"Bearer {config.API_KEY}"
            if config.API_MODEL:
                payload = {**payload, "model": config.API_MODEL}
            path = config.CHAT_PATH if path == "/v1/chat/completions" else path
            tries = max(1, config.API_RETRIES)
        for attempt in range(tries):
            r = requests.post(f"{ep.url}{path}", json=payload, headers=headers, timeout=timeout)
            if r.status_code in (429, 503) and attempt < tries - 1:        # rate limited: wait as asked, then retry
                try:
                    wait = float(r.headers.get("retry-after", 0))
                except ValueError:
                    wait = 0
                time.sleep(min(max(wait, 2.0 * (attempt + 1)), 20))
                continue
            r.raise_for_status()
            return r.json()

    def _run(self, prefer: str, path: str, payload: dict) -> tuple[dict, Endpoint, int, list[str]]:
        """Returns (json, endpoint used, latency ms, failed attempts before success)."""
        errors = []
        order = self._order(prefer)
        for i, ep in enumerate(order):
            slot = ep.tier == "quality"
            # If other endpoints remain, skip a busy Gemma quickly; if it is the last option, queue for it.
            wait = 1 if i < len(order) - 1 else config.QUALITY_TIMEOUT
            if slot and not self._quality_slots.acquire(timeout=wait):
                errors.append(f"{ep.label}: busy")
                continue
            t0 = time.time()
            try:
                data = self._post(ep, path, payload)
                return data, ep, int((time.time() - t0) * 1000), errors
            except requests.RequestException as e:
                ep.mark_down()
                errors.append(f"{ep.label}: {type(e).__name__}")      # no addresses in anything a client can see
                log.warning("model %s (%s) failed: %s", ep.label, ep.url, e)
            finally:
                if slot:
                    self._quality_slots.release()
        raise NoModelAvailable("; ".join(errors) or "no model endpoints configured (set AI_FAST_URLS / AI_QUALITY_URL)")

    def chat_ex(self, messages: list[dict], prefer: str = "fast", max_tokens: int = 512, temperature: float = 0.4) -> dict:
        """Like chat() but also reports which endpoint answered, how long it took and any fallbacks."""
        data, ep, ms, tried = self._run(
            prefer, "/v1/chat/completions",
            {"messages": messages, "max_tokens": max_tokens, "temperature": temperature},
        )
        usage = data.get("usage") or {}
        return {
            "text": data["choices"][0]["message"]["content"].strip(),
            "tier": ep.tier, "model": ep.label, "ms": ms, "fallbacks": tried,
            "tokens": usage.get("completion_tokens"),
        }

    def chat(self, messages: list[dict], prefer: str = "fast", max_tokens: int = 512, temperature: float = 0.4) -> tuple[str, str]:
        r = self.chat_ex(messages, prefer, max_tokens, temperature)
        return r["text"], r["tier"]

    def complete(self, prompt: str, max_tokens: int, stop: list[str] | None = None, prefer: str = "fast") -> tuple[str, str]:
        data, ep, _, _ = self._run(
            prefer, "/v1/completions",
            {"prompt": prompt, "max_tokens": max_tokens, "temperature": 0.2, "stop": stop or ["\n\n"]},
        )
        return data["choices"][0]["text"], ep.tier


router = ModelRouter()
