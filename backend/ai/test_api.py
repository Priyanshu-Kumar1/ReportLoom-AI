"""End-to-end API test (real Django views + routing, fake model servers).

Run:  LOCAL_DEV=1 python manage.py test ai.test_api
"""
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase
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
        cls.router.fast, cls.router.quality = [Endpoint(fast_url, "fast")], [Endpoint(q_url, "quality")]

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
        self.assertTrue(r.json()["models"]["fast"][0]["up"])
        self.assertIn("ram_free_mb", r.json()["resources"])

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
