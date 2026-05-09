import json

from django.http import StreamingHttpResponse
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from authentication.customauthclass.authentication import CookieJWTAuthentication

from . import autocomplete, guard, pipeline, templates
from .router import NoModelAvailable, router


class _Base(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [CookieJWTAuthentication]


def _error_payload(e: Exception) -> dict:
    if isinstance(e, guard.ResourceLimit):
        return {"error": str(e), "code": "resource_limit"}
    if isinstance(e, NoModelAvailable):
        return {"error": "No AI model reachable. Start the models in GPU Manager.", "detail": str(e), "code": "no_model"}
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
    return dict(
        research_mode=research_mode if research_mode in ("auto", "on", "off") else "auto",
        topic=topic[:300],
        data=str(request.data.get("data", ""))[:20000],
        urls=[u for u in request.data.get("urls", []) if isinstance(u, str)][:10],
        mode=mode if mode in ("fast", "balanced", "quality") else "balanced",
        style=style if style in templates.STYLES else "ieee",
        pages=pages if str(pages).isdigit() and 1 <= int(pages) <= 6 else None,
    ), None


class AIStatus(_Base):
    """Which model endpoints are up, plus local RAM/disk headroom."""

    def get(self, request):
        return Response({"models": router.status(), "resources": guard.snapshot()})


class Autocomplete(_Base):
    def post(self, request):
        try:
            return Response(autocomplete.suggest(str(request.data.get("before", "")), str(request.data.get("after", ""))))
        except Exception as e:
            return _fail(e)


class GenerateDocument(_Base):
    """Blocking version: returns the finished document as one JSON object."""

    def post(self, request):
        kw, err = _params(request)
        if err:
            return err
        try:
            return Response(pipeline.generate(**kw))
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
                    yield json.dumps(ev, ensure_ascii=False) + "\n"
            except Exception as e:  # noqa: BLE001 - becomes a final error event the UI can display
                yield json.dumps({"type": "error", **_error_payload(e)}) + "\n"

        resp = StreamingHttpResponse(lines(), content_type="application/x-ndjson")
        resp["Cache-Control"] = "no-cache"
        resp["X-Accel-Buffering"] = "no"
        return resp
