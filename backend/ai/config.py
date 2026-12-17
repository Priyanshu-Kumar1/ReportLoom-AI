"""ReportLoom AI configuration.

Two model tiers:
  fast    - small, lightweight models (1B-4B GGUF on llama.cpp servers). Used for
            autocomplete, planning, extraction and parallel section drafting.
  quality - the big, slow model (Gemma on the GPU Manager, port 8009). Used only
            where quality matters (final polish) and as a fallback.

All endpoints are plain OpenAI-compatible llama.cpp servers, set through env vars:
  AI_FAST_URLS     comma-separated base URLs, e.g. http://127.0.0.1:8010,http://127.0.0.1:8011
  AI_QUALITY_URL   e.g. http://127.0.0.1:8009   (leave empty to run everything in the fast mode)
"""
import os

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))


def _urls(name: str) -> list[str]:
    return [u.strip().rstrip("/") for u in os.getenv(name, "").split(",") if u.strip()]


FAST_URLS = _urls("AI_FAST_URLS")
QUALITY_URLS = _urls("AI_QUALITY_URL")

# Hosted model API (an https endpoint, e.g. a free OpenAI-compatible provider). The key lives only in the server's
# environment; it is sent as a bearer token and never reaches a browser.
API_KEY = os.getenv("AI_API_KEY", "")
API_MODEL = os.getenv("AI_API_MODEL", "")             # model name the provider expects; empty for local llama.cpp
CHAT_PATH = os.getenv("AI_CHAT_PATH", "/v1/chat/completions")
API_RETRIES = int(os.getenv("AI_API_RETRIES", "4"))   # free tiers answer 429 when a burst is too big: wait and retry

# Request budgets (seconds). The slow tier gets more time; the fast tier fails
# quickly so the router can move on to the next endpoint.
FAST_TIMEOUT = float(os.getenv("AI_FAST_TIMEOUT", "20"))
QUALITY_TIMEOUT = float(os.getenv("AI_QUALITY_TIMEOUT", "120"))
HEALTH_TTL = float(os.getenv("AI_HEALTH_TTL", "15"))  # how long a health probe is trusted

# Parallelism. Gemma is started with --parallel 8, but we stay well below that.
MAX_PARALLEL_SECTIONS = int(os.getenv("AI_MAX_PARALLEL_SECTIONS", "4"))
MAX_QUALITY_INFLIGHT = int(os.getenv("AI_MAX_QUALITY_INFLIGHT", "4"))

# Resource guard: refuse heavy work instead of filling RAM or disk.
MIN_FREE_RAM_MB = int(os.getenv("AI_MIN_FREE_RAM_MB", "1200"))
MIN_FREE_DISK_GB = float(os.getenv("AI_MIN_FREE_DISK_GB", "5"))
CACHE_DIR = os.getenv("AI_CACHE_DIR", os.path.join(os.path.dirname(__file__), ".cache"))

# Web reader limits.
WEB_MAX_BYTES = int(os.getenv("AI_WEB_MAX_BYTES", str(1_500_000)))
WEB_TIMEOUT = float(os.getenv("AI_WEB_TIMEOUT", "10"))
WEB_MAX_URLS = int(os.getenv("AI_WEB_MAX_URLS", "5"))
CHUNK_CHARS = 900
TOP_K_CHUNKS = 4

# Autocomplete.
COMPLETE_MAX_TOKENS = int(os.getenv("AI_COMPLETE_MAX_TOKENS", "40"))
COMPLETE_CONTEXT_CHARS = int(os.getenv("AI_COMPLETE_CONTEXT_CHARS", "1500"))
