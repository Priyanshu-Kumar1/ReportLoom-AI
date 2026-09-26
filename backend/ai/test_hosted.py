"""Hosted-demo pieces: the hosted model API path of the router, and Django serving the exported website."""
import os
import tempfile
from unittest import mock

from django.test import SimpleTestCase, override_settings

from . import config
from .router import Endpoint, ModelRouter, NoModelAvailable


class _Resp:
    def __init__(self, status=200, body=None, headers=None):
        self.status_code, self._body, self.headers = status, body or {}, headers or {}

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            raise requests.HTTPError(f"{self.status_code}")


OK = {"choices": [{"message": {"content": " hello "}}], "usage": {"completion_tokens": 2}}


def _router(url="https://api.example.test/openai"):
    r = ModelRouter()
    r.fast, r.quality = [Endpoint(url, "fast", "fast-1")], []
    return r


class HostedApi(SimpleTestCase):
    def test_sends_key_and_model_and_never_probes_health(self):
        with mock.patch.object(config, "API_KEY", "k-123"), mock.patch.object(config, "API_MODEL", "small-model"), \
                mock.patch("ai.router.requests.post", return_value=_Resp(200, OK)) as post, \
                mock.patch("ai.router.requests.get") as get:
            out = _router().chat_ex([{"role": "user", "content": "hi"}])
        self.assertEqual(out["text"], "hello")
        args, kwargs = post.call_args
        self.assertEqual(args[0], "https://api.example.test/openai/v1/chat/completions")
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer k-123")
        self.assertEqual(kwargs["json"]["model"], "small-model")
        get.assert_not_called()

    def test_custom_chat_path(self):
        with mock.patch.object(config, "API_KEY", "k"), mock.patch.object(config, "CHAT_PATH", "/chat/completions"), \
                mock.patch("ai.router.requests.post", return_value=_Resp(200, OK)) as post:
            _router().chat_ex([{"role": "user", "content": "hi"}])
        self.assertTrue(post.call_args[0][0].endswith("/openai/chat/completions"))

    def test_rate_limit_is_retried_then_succeeds(self):
        seq = [_Resp(429, headers={"retry-after": "0"}), _Resp(429), _Resp(200, OK)]
        with mock.patch.object(config, "API_KEY", "k"), mock.patch.object(config, "API_RETRIES", 4), \
                mock.patch("ai.router.time.sleep") as sleep, mock.patch("ai.router.requests.post", side_effect=seq) as post:
            out = _router().chat_ex([{"role": "user", "content": "hi"}])
        self.assertEqual(out["text"], "hello")
        self.assertEqual(post.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    def test_gives_up_cleanly_and_leaks_nothing(self):
        with mock.patch.object(config, "API_KEY", "secret-key"), mock.patch.object(config, "API_RETRIES", 2), \
                mock.patch("ai.router.time.sleep"), mock.patch("ai.router.requests.post", return_value=_Resp(429)):
            with self.assertRaises(NoModelAvailable) as cm:
                _router().chat_ex([{"role": "user", "content": "hi"}])
        self.assertNotIn("secret-key", str(cm.exception))
        self.assertNotIn("api.example.test", str(cm.exception))

    def test_without_a_key_the_endpoint_counts_as_down(self):
        with mock.patch.object(config, "API_KEY", ""):
            self.assertFalse(_router().fast[0].healthy())


class SiteServing(SimpleTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = self.tmp.name
        os.makedirs(os.path.join(root, "_next", "static"))
        for name, body in {"index.html": "home", "auth.html": "login", "404.html": "nope"}.items():
            with open(os.path.join(root, name), "w") as f:
                f.write(body)
        with open(os.path.join(root, "_next", "static", "a.js"), "w") as f:
            f.write("1")
        with open(os.path.join(os.path.dirname(root), "secret.txt"), "w") as f:
            f.write("outside")

    def tearDown(self):
        try:
            os.remove(os.path.join(os.path.dirname(self.tmp.name), "secret.txt"))
        except OSError:
            pass
        self.tmp.cleanup()

    def get(self, path):
        from backend.site import serve_site
        from django.test import RequestFactory
        with override_settings(SITE_DIR=self.tmp.name):
            r = serve_site(RequestFactory().get("/" + path), path)
            return r.status_code, b"".join(r.streaming_content).decode(), r

    def test_pages_resolve_without_extension(self):
        self.assertEqual(self.get("auth")[:2], (200, "login"))
        self.assertEqual(self.get("")[:2], (200, "home"))

    def test_static_assets_are_cached_and_typed(self):
        status, _, r = self.get("_next/static/a.js")
        self.assertEqual(status, 200)
        self.assertIn("immutable", r["Cache-Control"])
        self.assertIn("javascript", r["Content-Type"])

    def test_unknown_page_is_404_and_cannot_escape_the_folder(self):
        self.assertEqual(self.get("missing")[:2], (404, "nope"))
        self.assertEqual(self.get("../secret.txt")[0], 404)
        self.assertEqual(self.get("%2e%2e/secret.txt")[0], 404)

    def test_api_paths_are_never_served_as_pages(self):
        from django.http import Http404
        with self.assertRaises(Http404):
            self.get("api/anything")
