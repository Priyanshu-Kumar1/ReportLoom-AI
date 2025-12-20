"""End-to-end API test (real Django views + routing, fake model servers).

Run:  LOCAL_DEV=1 python manage.py test ai.test_api
"""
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
        q_url, cls.q_calls, cls.s2 = make_server("gemma", delay=0.2)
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
        self.assertIn(self.client.post("/api/ai/generate/", {"topic": "x"}, format="json").status_code, (401, 403))

    def test_status_endpoint(self):
        self._login()
        with patch("ai.views.router", self.router):
            r = self.client.get("/api/ai/status/")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["models"]["fast"][0]["up"])
        self.assertIn("ram_free_mb", r.json()["resources"])

    def test_generate_fast_mode(self):
        self._login()
        with patch.object(pipeline, "router", self.router):
            r = self.client.post("/api/ai/generate/", {"topic": "Solar power", "mode": "fast"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(len(r.json()["sections"]), 4)

    def test_generate_requires_topic(self):
        self._login()
        self.assertEqual(self.client.post("/api/ai/generate/", {}, format="json").status_code, 400)

    def test_autocomplete(self):
        self._login()
        with patch.object(autocomplete, "router", self.router):
            r = self.client.post("/api/ai/autocomplete/", {"before": "The quarterly revenue grew because of"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertIn("next words", r.json()["suggestion"])

    def test_no_models_returns_503_with_clear_message(self):
        self._login()
        empty = ModelRouter()
        empty.fast, empty.quality = [], []
        with patch.object(pipeline, "router", empty):
            r = self.client.post("/api/ai/generate/", {"topic": "x", "mode": "fast"}, format="json")
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.json()["code"], "no_model")
