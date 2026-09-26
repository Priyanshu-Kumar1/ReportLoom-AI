"""End-to-end API test (real Django views + routing, fake model servers).

Run:  LOCAL_DEV=1 python manage.py test ai.test_api
"""
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from rest_framework.test import APIClient

from ai import autocomplete, pipeline
from ai.router import Endpoint, ModelRouter
from ai.tests_pipeline import make_server


class AIApiTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        fast_url, cls.fast_calls, cls.s1 = make_server("fast")
        q_url, cls.q_calls, cls.s2 = make_server("gemma", delay=0.1)
        cls.router = ModelRouter()
        cls.router.fast, cls.router.quality = [Endpoint(fast_url, "fast", "fast-1")], [Endpoint(q_url, "quality", "quality-1")]

    @classmethod
    def tearDownClass(cls):
        cls.s1.shutdown(), cls.s2.shutdown()
        super().tearDownClass()

    def setUp(self):
        autocomplete._cache.clear()
        self.client = APIClient()

    def _login(self):
        self.client.force_authenticate(user=get_user_model()(username="tester"))

    def test_requires_auth(self):
        for path in ("generate", "generate/stream"):
            self.assertIn(self.client.post(f"/api/ai/{path}/", {"topic": "x"}, format="json").status_code, (401, 403))

    def test_status_endpoint(self):
        self._login()
        with patch("ai.views.router", self.router):
            r = self.client.get("/api/ai/status/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"ready": True})        # only "can the AI answer?", nothing about models or machines

    def test_generate_returns_a_structured_document(self):
        self._login()
        with patch.object(pipeline, "router", self.router):
            r = self.client.post("/api/ai/generate/", {"topic": "Solar power", "mode": "fast"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertEqual(body["sections"][0]["heading"], "Introduction")
        self.assertEqual(body["sections"][-1]["heading"], "Conclusion")
        self.assertTrue(body["abstract"])

    def test_generate_honours_style_and_pages(self):
        self._login()
        with patch.object(pipeline, "router", self.router):
            r = self.client.post("/api/ai/generate/", {"topic": "x", "mode": "fast", "style": "report", "pages": 6}, format="json")
        self.assertEqual(len(r.json()["sections"]), 9)
        self.assertEqual(r.json()["abstract_label"], "Executive Summary")

    def test_generate_requires_topic(self):
        self._login()
        self.assertEqual(self.client.post("/api/ai/generate/", {}, format="json").status_code, 400)
        self.assertEqual(self.client.post("/api/ai/generate/stream/", {}, format="json").status_code, 400)

    def test_stream_endpoint_sends_ndjson_events(self):
        self._login()
        with patch.object(pipeline, "router", self.router):
            r = self.client.post("/api/ai/generate/stream/", {"topic": "Solar power", "mode": "fast"}, format="json")
            raw = b"".join(r.streaming_content).decode()
        self.assertEqual(r.status_code, 200)
        self.assertIn("ndjson", r["Content-Type"])
        events = [json.loads(line) for line in raw.splitlines()]
        self.assertEqual(events[0]["type"], "start")
        self.assertEqual(events[-1]["type"], "done")
        self.assertEqual(sum(e["type"] == "section" and e["status"] == "done" for e in events), 5)

    def test_autocomplete(self):
        self._login()
        with patch.object(autocomplete, "router", self.router):
            r = self.client.post("/api/ai/autocomplete/", {"before": "The quarterly revenue grew because of"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["suggestion"].strip())

    def test_no_models_returns_503_with_clear_message(self):
        self._login()
        empty = ModelRouter()
        empty.fast, empty.quality = [], []
        with patch.object(pipeline, "router", empty):
            r = self.client.post("/api/ai/generate/", {"topic": "x", "mode": "fast"}, format="json")
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.json()["code"], "no_model")

    def test_stream_reports_errors_as_an_event_not_a_crash(self):
        self._login()
        empty = ModelRouter()
        empty.fast, empty.quality = [], []
        with patch.object(pipeline, "router", empty):
            r = self.client.post("/api/ai/generate/stream/", {"topic": "x", "mode": "fast"}, format="json")
            events = [json.loads(l) for l in b"".join(r.streaming_content).decode().splitlines()]
        self.assertEqual(events[-1]["type"], "error")
        self.assertEqual(events[-1]["code"], "no_model")

    # ------------------------------------------------------------------ nothing about the model servers reaches a client
    def _addresses(self):
        from urllib.parse import urlparse
        out = []
        for ep in self.router.fast + self.router.quality:
            u = urlparse(ep.url)
            out += [ep.url, u.netloc, u.hostname, str(u.port)]
        return out

    def _assert_clean(self, text: str):
        for a in self._addresses():
            self.assertNotIn(a, text, f"model address {a!r} leaked to the client")

    def test_every_ai_endpoint_requires_login(self):
        for method, path in (("get", "status"), ("post", "autocomplete"), ("post", "generate"), ("post", "generate/stream")):
            r = getattr(self.client, method)(f"/api/ai/{path}/", {"topic": "x", "before": "x" * 40}, format="json") if method == "post" else self.client.get(f"/api/ai/{path}/")
            self.assertIn(r.status_code, (401, 403), f"{path} must require authentication")

    def test_status_shows_labels_only(self):
        self._login()
        with patch("ai.views.router", self.router):
            body = self.client.get("/api/ai/status/").content.decode()
        self._assert_clean(body)
        for word in ("fast", "quality", "tier", "model", "latency", "ram_", "disk_"):
            self.assertNotIn(word, body.lower(), f"{word!r} must not appear in the status response")

    def test_stream_and_blocking_responses_contain_no_model_address(self):
        self._login()
        with patch.object(pipeline, "router", self.router), patch("ai.views.router", self.router):
            streamed = b"".join(self.client.post("/api/ai/generate/stream/", {"topic": "Solar power", "mode": "balanced"}, format="json").streaming_content).decode()
            blocking = self.client.post("/api/ai/generate/", {"topic": "Solar power", "mode": "fast"}, format="json").content.decode()
        self._assert_clean(streamed)
        self._assert_clean(blocking)
        # nothing about how the AI works: no model names or aliases, tiers, retries, or server resource figures
        for text in (streamed, blocking):
            for key in ('"model"', '"models"', '"tier"', '"tiers"', '"plan_tier"', '"fallbacks"', '"latency_ms"', '"ram_free_mb"', '"disk_free_gb"'):
                self.assertNotIn(key, text, f"{key} leaked to the client")
            for word in ("fast-1", "quality-1", "qwen"):
                self.assertNotIn(word, text.lower())

    def test_error_responses_do_not_reveal_addresses(self):
        self._login()
        dead = ModelRouter()
        dead.fast = [Endpoint("http://127.0.0.1:9", "fast", "fast-1")]       # nothing listens there
        dead.quality = []
        with patch.object(pipeline, "router", dead), patch("ai.views.router", dead):
            blocking = self.client.post("/api/ai/generate/", {"topic": "x", "mode": "fast"}, format="json")
            events = b"".join(self.client.post("/api/ai/generate/stream/", {"topic": "x", "mode": "fast"}, format="json").streaming_content).decode()
        for text in (blocking.content.decode(), events):
            self.assertNotIn("127.0.0.1", text)
            self.assertNotIn(":9", text.replace("code", ""))
        self.assertEqual(blocking.status_code, 503)
        self.assertEqual(blocking.json()["code"], "no_model")
        self.assertNotIn("detail", blocking.json())

    def test_scrub_removes_every_form_of_the_address(self):
        from ai.views import scrub
        with patch("ai.views.router", self.router):
            ep = self.router.fast[0]
            from urllib.parse import urlparse
            host = urlparse(ep.url).netloc
            self.assertEqual(scrub(f"see {ep.url}/health and {host} ok"), "see [model]/health and [model] ok")

    # ------------------------------------------------------------------ dropped data files and the period
    def test_extract_requires_login_and_files(self):
        self.assertIn(self.client.post("/api/ai/extract/", {}, format="multipart").status_code, (401, 403))
        self._login()
        self.assertEqual(self.client.post("/api/ai/extract/", {}, format="multipart").status_code, 400)

    def test_extract_reads_uploaded_files(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        self._login()
        csv_bytes = b"year,revenue" + bytes([10]) + b"2020,10" + bytes([10]) + b"2021,14" + bytes([10])
        r = self.client.post("/api/ai/extract/", {"files": [SimpleUploadedFile("sales.csv", csv_bytes),
                                                           SimpleUploadedFile("virus.exe", b"MZ")]}, format="multipart")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertIn("[File: sales.csv]", body["text"])
        self.assertIn("2021,14", body["text"])
        self.assertEqual([f["ok"] for f in body["files"]], [True, False])

    def test_generate_accepts_a_period_and_ignores_bad_dates(self):
        self._login()
        with patch.object(pipeline, "router", self.router):
            ok = self.client.post("/api/ai/generate/", {"topic": "Solar power", "mode": "fast", "date_from": "2026-06-30", "date_to": "2026-01-01"}, format="json")
            bad = self.client.post("/api/ai/generate/", {"topic": "Solar power", "mode": "fast", "date_from": "garbage"}, format="json")
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(bad.status_code, 200)

    # ------------------------------------------------------------------ saved documents
    def _user(self, name):
        from django.contrib.auth import get_user_model
        User = get_user_model()
        return User.objects.filter(username=name).first() or User.objects.create_user(username=name, password="x" + name * 3)

    def test_documents_require_login(self):
        self.assertIn(self.client.get("/api/ai/documents/").status_code, (401, 403))
        self.assertIn(self.client.post("/api/ai/documents/", {"title": "x"}, format="json").status_code, (401, 403))


class DocumentStorageTests(TestCase):
    """Saved documents live in the database: each user sees only their own."""

    def setUp(self):
        from django.contrib.auth import get_user_model
        User = get_user_model()
        self.alice = User.objects.create_user(username="alice", password="pw-alice-1")
        self.bob = User.objects.create_user(username="bob", password="pw-bob-1")
        self.api = APIClient()

    def _as(self, user):
        self.api.force_authenticate(user=user)

    def test_create_list_open_update_delete(self):
        self._as(self.alice)
        r = self.api.post("/api/ai/documents/", {"title": "Report A", "topic": "INR", "style": "ieee", "content": "<h1>Report A</h1>", "words": 120, "pages": 2}, format="json")
        self.assertEqual(r.status_code, 201)
        doc_id = r.json()["id"]
        self.assertEqual([d["title"] for d in self.api.get("/api/ai/documents/").json()], ["Report A"])
        self.assertNotIn("content", self.api.get("/api/ai/documents/").json()[0])            # the list stays light
        self.assertEqual(self.api.get(f"/api/ai/documents/{doc_id}/").json()["content"], "<h1>Report A</h1>")
        r = self.api.put(f"/api/ai/documents/{doc_id}/", {"title": "Report A v2", "content": "<p>changed</p>", "words": 5}, format="json")
        self.assertEqual(r.json()["title"], "Report A v2")
        self.assertEqual(self.api.get(f"/api/ai/documents/{doc_id}/").json()["content"], "<p>changed</p>")
        self.assertEqual(self.api.delete(f"/api/ai/documents/{doc_id}/").status_code, 204)
        self.assertEqual(self.api.get("/api/ai/documents/").json(), [])

    def test_users_cannot_see_or_touch_each_others_documents(self):
        self._as(self.alice)
        doc_id = self.api.post("/api/ai/documents/", {"title": "Private", "content": "secret"}, format="json").json()["id"]
        self._as(self.bob)
        self.assertEqual(self.api.get("/api/ai/documents/").json(), [])
        self.assertEqual(self.api.get(f"/api/ai/documents/{doc_id}/").status_code, 404)
        self.assertEqual(self.api.put(f"/api/ai/documents/{doc_id}/", {"title": "hacked"}, format="json").status_code, 404)
        self.assertEqual(self.api.delete(f"/api/ai/documents/{doc_id}/").status_code, 404)
        self._as(self.alice)
        self.assertEqual(self.api.get(f"/api/ai/documents/{doc_id}/").json()["title"], "Private")      # untouched

    def test_limits_and_bad_input(self):
        self._as(self.alice)
        too_big = self.api.post("/api/ai/documents/", {"title": "Big", "content": "x" * (8 * 1024 * 1024 + 1)}, format="json")
        self.assertEqual(too_big.status_code, 400)
        r = self.api.post("/api/ai/documents/", {"title": "t" * 500, "words": "many", "pages": 99999}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(len(r.json()["title"]), 200)
        self.assertEqual(r.json()["pages"], 500)
        self.assertEqual(self.api.get("/api/ai/documents/00000000-0000-0000-0000-000000000000/").status_code, 404)

