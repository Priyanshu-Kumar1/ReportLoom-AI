import datetime
import json
import logging
from urllib.parse import urlparse

from django.http import StreamingHttpResponse
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from authentication.customauthclass.authentication import CookieJWTAuthentication

from . import autocomplete, config, guard, pipeline, templates
from .models import Document
from .router import NoModelAvailable, router


log = logging.getLogger(__name__)


def _hidden_strings() -> list[str]:
    """Every way a model server could be written down: full URL, host:port, bare host (longest first)."""
    out = set()
    for ep in router.fast + router.quality:
        u = urlparse(ep.url)
        out.update({ep.url, u.netloc, u.hostname or ""})
    return sorted((x for x in out if len(x) > 3), key=len, reverse=True)


# Internals the browser must never see: which model answered, how the machines are doing, retries.
_PRIVATE_KEYS = {"tier", "tiers", "model", "models", "plan_tier", "fallbacks", "latency_ms", "up", "expanded",
                 "ram_free_mb", "ram_percent", "disk_free_gb"}


def public(obj):
    """Recursively drop internal keys so responses describe the document, not the infrastructure."""
    if isinstance(obj, dict):
        return {k: public(v) for k, v in obj.items() if k not in _PRIVATE_KEYS}
    if isinstance(obj, list):
        return [public(v) for v in obj]
    return obj


def scrub(text: str) -> str:
    """Defence in depth: nothing that reaches a browser may contain the address of a model server."""
    for h in _hidden_strings():
        text = text.replace(h, "[model]")
    return text


class _Base(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [CookieJWTAuthentication]


def _error_payload(e: Exception) -> dict:
    if isinstance(e, guard.ResourceLimit):
        return {"error": str(e), "code": "resource_limit"}
    if isinstance(e, NoModelAvailable):
        log.warning("no model reachable: %s", e)                       # details stay in the server log
        return {"error": "No AI model is reachable right now. Please try again in a moment.", "code": "no_model"}
    return {"error": f"Unexpected error: {type(e).__name__}", "code": "internal"}


def _fail(e: Exception):
    payload = _error_payload(e)
    if payload["code"] == "internal":
        raise e
    return Response(payload, status=status.HTTP_503_SERVICE_UNAVAILABLE)


def _params(request):
    """Validate the generate request. Returns (kwargs, None) or (None, error Response)."""
    topic = str(request.data.get("topic", "")).strip()
    if not topic:
        return None, Response({"error": "topic is required"}, status=status.HTTP_400_BAD_REQUEST)
    mode = request.data.get("mode", "balanced")
    style = request.data.get("style", "ieee")
    pages = request.data.get("pages")
    research_mode = request.data.get("research", "auto")

    def iso(v):
        try:
            return datetime.date.fromisoformat(str(v)[:10]).isoformat() if v else ""
        except ValueError:
            return ""
    d_from, d_to = iso(request.data.get("date_from")), iso(request.data.get("date_to"))
    if d_from and d_to and d_to < d_from:
        d_from, d_to = d_to, d_from
    return dict(
        period=(d_from, d_to) if d_from else None,
        research_mode=research_mode if research_mode in ("auto", "on", "off") else "auto",
        topic=topic[:300],
        data=str(request.data.get("data", ""))[:20000],
        urls=[u for u in request.data.get("urls", []) if isinstance(u, str)][:10],
        # Without a quality endpoint (the hosted demo) every request runs in the fast mode
        mode=mode if mode in ("fast", "balanced", "quality") and config.QUALITY_URLS else "fast",
        style=style if style in templates.STYLES else "ieee",
        pages=pages if str(pages).isdigit() and 1 <= int(pages) <= 6 else None,
    ), None


class AIStatus(_Base):
    """Which model endpoints are up, plus local RAM/disk headroom."""

    def get(self, request):
        ready = any(row["up"] for rows in router.status().values() for row in rows)
        return Response({"ready": ready})                    # nothing about models or machines


class Autocomplete(_Base):
    def post(self, request):
        try:
            return Response(public(autocomplete.suggest(str(request.data.get("before", "")), str(request.data.get("after", "")))))
        except Exception as e:
            return _fail(e)


MAX_CONTENT_BYTES = 8 * 1024 * 1024


def _doc_summary(d: Document) -> dict:
    return {"id": str(d.id), "title": d.title, "topic": d.topic, "style": d.style, "words": d.words, "pages": d.pages,
            "created_at": d.created_at.isoformat(), "updated_at": d.updated_at.isoformat()}


def _apply(d: Document, data) -> str | None:
    """Copy validated fields from the request onto the document. Returns an error message or None."""
    if "content" in data:
        c = str(data["content"])
        if len(c.encode("utf-8")) > MAX_CONTENT_BYTES:
            return "The document is too large to save (limit 8 MB)."
        d.content = c
    for field, limit in (("title", 200), ("topic", 300), ("style", 20)):
        if field in data:
            setattr(d, field, str(data[field])[:limit] or ("Untitled" if field == "title" else ""))
    for field, top in (("words", 10**7), ("pages", 500)):
        if field in data:
            try:
                setattr(d, field, max(0, min(int(data[field]), top)))
            except (TypeError, ValueError):
                pass
    return None


class DocumentList(_Base):
    """The signed-in user's documents (newest first), and creation of a new one."""

    def get(self, request):
        return Response([_doc_summary(d) for d in Document.objects.filter(owner=request.user).defer("content")])

    def post(self, request):
        d = Document(owner=request.user)
        err = _apply(d, request.data)
        if err:
            return Response({"error": err}, status=status.HTTP_400_BAD_REQUEST)
        d.save()
        return Response(_doc_summary(d), status=status.HTTP_201_CREATED)


class DocumentDetail(_Base):
    """One document. Everything is filtered by owner, so another user's id simply looks like 'not found'."""

    def _get(self, request, pk):
        return Document.objects.filter(owner=request.user, pk=pk).first()

    def get(self, request, pk):
        d = self._get(request, pk)
        if not d:
            return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)
        return Response({**_doc_summary(d), "content": d.content})

    def put(self, request, pk):
        d = self._get(request, pk)
        if not d:
            return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)
        err = _apply(d, request.data)
        if err:
            return Response({"error": err}, status=status.HTTP_400_BAD_REQUEST)
        d.save()
        return Response(_doc_summary(d))

    def delete(self, request, pk):
        d = self._get(request, pk)
        if not d:
            return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)
        d.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ExtractFiles(_Base):
    """Read dropped data files (CSV, XLSX, DOCX, PDF, TXT, MD, JSON) and return their text. Nothing is stored."""

    def post(self, request):
        uploads = request.FILES.getlist("files")
        if not uploads:
            return Response({"error": "no files were sent"}, status=status.HTTP_400_BAD_REQUEST)
        from . import files as filereader
        return Response(filereader.extract_many((f.name, f.read(filereader.MAX_BYTES + 1)) for f in uploads))


class GenerateDocument(_Base):
    """Blocking version: returns the finished document as one JSON object."""

    def post(self, request):
        kw, err = _params(request)
        if err:
            return err
        try:
            return Response(json.loads(scrub(json.dumps(public(pipeline.generate(**kw)), default=str))))
        except Exception as e:
            return _fail(e)


class GenerateStream(_Base):
    """Streaming version: newline-delimited JSON, one event per step, so the UI can show a live breakdown."""

    def post(self, request):
        kw, err = _params(request)
        if err:
            return err

        def lines():
            try:
                for ev in pipeline.generate_stream(**kw):
                    yield scrub(json.dumps(public(ev), ensure_ascii=False, default=str)) + "\n"
            except Exception as e:  # noqa: BLE001 - becomes a final error event the UI can display
                yield scrub(json.dumps({"type": "error", **_error_payload(e)})) + "\n"

        resp = StreamingHttpResponse(lines(), content_type="application/x-ndjson")
        resp["Cache-Control"] = "no-cache"
        resp["X-Accel-Buffering"] = "no"
        return resp
