"""Next-text prediction (like a code editor). Always the fast tier; cached by prefix."""
from collections import OrderedDict

from . import config
from .router import router

_cache: "OrderedDict[str, str]" = OrderedDict()
_MAX = 256


def suggest(before: str, after: str = "") -> dict:
    before = before[-config.COMPLETE_CONTEXT_CHARS:]
    if len(before.strip()) < 12:
        return {"suggestion": "", "tier": None}
    key = before[-300:]
    if key in _cache:
        _cache.move_to_end(key)
        return {"suggestion": _cache[key], "tier": "cache"}

    # Chat-tuned models give junk on raw completion, so ask for a continuation via the chat endpoint.
    text, tier = router.chat(
        [
            {"role": "system", "content": (
                "You are an autocomplete engine for a document editor. Continue the user's text with the "
                "next 8 to 20 words only. Output ONLY the continuation: no quotes, no explanation, "
                "never repeat the input.")},
            {"role": "user", "content": before},
        ],
        prefer="fast", max_tokens=config.COMPLETE_MAX_TOKENS, temperature=0.2,
    )
    text = text.strip()
    if text and not before.endswith((" ", "\n")) and text[0].isalnum():
        text = " " + text  # keep a space between the typed text and the suggestion
    # Do not repeat what is already after the cursor, and cut at a sentence end if possible.
    if after and text.strip() and after.lstrip().startswith(text.strip()[:20]):
        text = ""
    _cache[key] = text
    if len(_cache) > _MAX:
        _cache.popitem(last=False)
    return {"suggestion": text, "tier": tier}
