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

    prompt = (
        "The following is a professional document. Continue the text naturally.\n\n" + before
    )
    text, tier = router.complete(prompt, config.COMPLETE_MAX_TOKENS, stop=["\n\n", "\n#"], prefer="fast")
    text = text.rstrip()
    # Do not repeat what is already after the cursor, and cut at a sentence end if possible.
    if after and text.strip() and after.lstrip().startswith(text.strip()[:20]):
        text = ""
    _cache[key] = text
    if len(_cache) > _MAX:
        _cache.popitem(last=False)
    return {"suggestion": text, "tier": tier}
