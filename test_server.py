"""API tests. They run in offline mode, so they're free.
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

    def post(self, path, **body):
        return self.client.post(path, json={"session_id": self.sid, **body})

    def test_new_case_starts_on_night_one(self):
        self.assertEqual(self.state["night"], 1)
        self.assertEqual(self.state["witness"]["id"], "mara")
        self.assertFalse(self.state["online"])

    def test_ask_surfaces_memories(self):
        res = self.post("/api/ask", message="did anyone drop a blue card near your stall?")
        self.assertEqual(res.status_code, 200)
        st = res.json()["state"]
        self.assertTrue(any(c["id"] == "blue_card" for c in st["clues"]))
        self.assertEqual(st["hours"], 11)

    def test_locked_witness_gives_hint(self):
        res = self.post("/api/travel", witness="sela")
        self.assertEqual(res.status_code, 400)
        self.assertIn("archive", res.json()["detail"])

    def test_sessions_are_separate(self):
        other = self.client.post("/api/session").json()["session_id"]
        self.post("/api/ask", message="did anyone drop a blue card near your stall?")
        other_state = self.client.get(f"/api/state?session_id={other}").json()
        self.assertEqual(other_state["clues"], [])

    def test_report_ends_game(self):
        res = self.post("/api/report", answers={"breach": "no"})
        self.assertEqual(res.json()["state"]["phase"], "ended")

    def test_unknown_session_is_404(self):
        self.assertEqual(self.client.get("/api/state?session_id=nope").status_code, 404)

    def test_message_too_long_is_rejected(self):
        self.assertEqual(self.post("/api/ask", message="x" * 301).status_code, 422)

    def test_budgets_block_extra_calls(self):
        session = server.sessions[self.sid]
        session["game"].npcs["mara"].client = object()   # pretend we're online
        server.daily["calls"] = server.DAILY_LLM_CALLS
        with self.assertRaises(server.HTTPException):
            server.use_llm(session)
        server.daily["calls"] = 0

    def test_page_loads(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        self.assertIn("Memory Bureau", res.text)


if __name__ == "__main__":
    unittest.main()
