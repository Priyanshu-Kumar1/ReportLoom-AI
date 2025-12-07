from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from authentication.customauthclass.authentication import CookieJWTAuthentication

from . import autocomplete, guard, pipeline
from .router import NoModelAvailable, router


class _Base(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [CookieJWTAuthentication]


def _fail(e: Exception):
    if isinstance(e, guard.ResourceLimit):
        return Response({"error": str(e), "code": "resource_limit"}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
    if isinstance(e, NoModelAvailable):
        return Response({"error": "No AI model reachable. Start the models in GPU Manager.", "detail": str(e), "code": "no_model"},
                        status=status.HTTP_503_SERVICE_UNAVAILABLE)
    raise e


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
    def post(self, request):
        topic = str(request.data.get("topic", "")).strip()
        if not topic:
            return Response({"error": "topic is required"}, status=status.HTTP_400_BAD_REQUEST)
        mode = request.data.get("mode", "balanced")
        if mode not in ("fast", "balanced", "quality"):
            mode = "balanced"
        urls = [u for u in request.data.get("urls", []) if isinstance(u, str)]
        try:
            return Response(pipeline.generate(topic, str(request.data.get("data", "")), urls, mode))
        except Exception as e:
            return _fail(e)
