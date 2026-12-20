"""API tests. They run in offline mode (no API key), so they're free.
Run: python -m unittest -v
"""
import os
import unittest

os.environ["MEMORY_BUREAU_OFFLINE"] = "1"  # never call the real API in tests

from fastapi.testclient import TestClient

import server


class TestAPI(unittest.TestCase):
    def setUp(self):
        server.sessions.clear()
        self.client = TestClient(server.app)
        data = self.client.post("/api/session").json()
        self.sid = data["session_id"]
        self.state = data["state"]

    def test_new_session_starts_clean(self):
        self.assertEqual(self.state["stability"], 100)
        self.assertEqual(self.state["conflicts"], [])
        self.assertFalse(self.state["online"])

    def test_chat_returns_recalled_memories(self):
        res = self.client.post("/api/chat", json={"session_id": self.sid, "message": "tell me about your brother"})
        self.assertEqual(res.status_code, 200)
        self.assertIn("m4", res.json()["state"]["recalled"])

    def test_sessions_are_separate(self):
        other = self.client.post("/api/session").json()["session_id"]
        self.client.post("/api/forget", json={"session_id": self.sid, "memory_id": "m3"})
        other_ids = [m["id"] for m in self.client.get(f"/api/state?session_id={other}").json()["memories"]]
        self.assertIn("m3", other_ids)

    def test_forget_unknown_memory_is_404(self):
        res = self.client.post("/api/forget", json={"session_id": self.sid, "memory_id": "m99"})
        self.assertEqual(res.status_code, 404)

    def test_unknown_session_is_404(self):
        res = self.client.get("/api/state?session_id=nope")
        self.assertEqual(res.status_code, 404)

    def test_message_too_long_is_rejected(self):
        res = self.client.post("/api/chat", json={"session_id": self.sid, "message": "x" * 301})
        self.assertEqual(res.status_code, 422)

    def test_page_loads(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        self.assertIn("Memory Bureau", res.text)


if __name__ == "__main__":
    unittest.main()
