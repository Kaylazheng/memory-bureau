"""Tests for the game rules: sealed memories, clues, time, suspicion, Renn's moves, endings.
A fake model stands in for Claude, so these run offline and cost nothing.
Run: python -m unittest -v
"""
import json
import os
import types
import unittest

os.environ["MEMORY_BUREAU_OFFLINE"] = "1"

import game as g
from game import Game, GameError


class Block:
    def __init__(self, kind, text=None):
        self.type, self.text = kind, text


class FakeClient:
    """Answers like an NPC (with a tone tag) and labels facts as told."""
    def __init__(self):
        self.messages = self
        self.tone = "calm"
        self.facts = {}

    def create(self, **kw):
        if "label memories" in kw["system"]:
            text = json.dumps(self.facts)
        else:
            text = f"Some answer.\n[[{self.tone}]]"
        return types.SimpleNamespace(content=[Block("thinking"), Block("text", text)])


def new_game():
    fake = FakeClient()
    return Game(client=fake), fake


class TestSurfacing(unittest.TestCase):
    def test_memories_start_sealed(self):
        game, _ = new_game()
        sealed = [m for m in game.state()["memories"] if m["sealed"]]
        self.assertEqual(len(sealed), 7)            # only m1 is open at the start
        self.assertEqual(sealed[0]["text"], "")     # sealed text is hidden from the page

    def test_asking_surfaces_memory_and_pins_clue(self):
        game, _ = new_game()
        result = game.ask("Did anyone drop a card near your stall?")
        self.assertIn("m3", result["recalled"])
        self.assertIn("blue_card", game.clues)
        self.assertIn("blue_card", result["new_clues"])

    def test_tone_tag_is_removed_from_answer(self):
        game, _ = new_game()
        self.assertNotIn("[[", game.ask("hello")["answer"])

    def test_cannot_edit_sealed_memory(self):
        game, _ = new_game()
        with self.assertRaises(GameError):
            game.edit("m2", "I saw nothing.")


class TestWitnesses(unittest.TestCase):
    def test_sela_locked_until_lead_found(self):
        game, _ = new_game()
        with self.assertRaises(GameError):
            game.travel("sela")
        game.ask("Did anyone drop a card near your stall?")   # finds the blue card
        game.travel("sela")
        self.assertEqual(game.current, "sela")

    def test_cross_witness_contradiction(self):
        game, fake = new_game()
        game.ask("Were you open last Tuesday night?")         # surfaces m2 / m6
        fake.facts = {"mara_open_tuesday_night": False, "man_crossed_wall": False}
        game.edit("m2", "Last Tuesday I closed early and saw nothing.")
        keys = {k for c in game.cross_conflicts() for k in c["keys"]}
        self.assertIn("mara_open_tuesday_night", keys)        # Teo still remembers her stall open


class TestPressure(unittest.TestCase):
    def test_hostile_witness_shuts_down_and_reports_you(self):
        game, fake = new_game()
        fake.tone = "hostile"
        for _ in range(8):
            game.ask("Tell me what you're hiding.")
            if "mara" in game.shut_down:
                break
        self.assertIn("mara", game.shut_down)
        self.assertGreaterEqual(game.heat, g.HEAT_SHUTDOWN)
        with self.assertRaises(GameError):
            game.ask("Please?")

    def test_time_runs_out_into_report(self):
        game, _ = new_game()
        for _ in range(game.case["nights"] * game.case["hours_per_night"]):
            if game.phase != "play":
                break
            game.ask("How's business?")
        self.assertEqual(game.phase, "report")
        with self.assertRaises(GameError):
            game.ask("One more thing")

    def test_renn_tidies_mara_on_night_three(self):
        game, _ = new_game()
        while game.night < 3:
            game.ask("How's business?")
        self.assertEqual(game.npcs["mara"].memory.get("m3").facts, {"card_at_stall": False})

    def test_renn_scrubs_archive_if_you_traced_his_card(self):
        game, _ = new_game()
        game.ask("Did anyone drop a card near your stall?")
        game.travel("sela")
        game.ask("Who does blue card R-114 belong to?")
        self.assertIn("renn_card", game.clues)
        while game.night < 3:
            game.ask("How are you holding up?")
        self.assertIsNone(game.npcs["sela"].memory.get("s4"))


class TestMemorySystems(unittest.TestCase):
    def test_minds_start_full(self):
        game, _ = new_game()
        store = game.npcs["mara"].memory
        self.assertTrue(store.is_full())

    def test_plant_evicts_least_recently_used(self):
        game, _ = new_game()
        game.ask("Do you have family? Tell me about your brother.")   # recalls m4, so it's fresh
        store = game.npcs["mara"].memory
        before = {m.id for m in store.memories}
        expected = store.eviction_candidate()
        game.plant("I closed the stall early on Tuesday.")
        after = {m.id for m in store.memories}
        self.assertEqual(len(after), store.capacity)               # still exactly full
        self.assertEqual(before - after, {expected.id})            # the LRU one left
        self.assertIn("m4", after)                                 # the recently recalled one stayed
        self.assertEqual(game.ledger[-1]["op"], "EVICT")

    def test_every_write_is_logged_with_checksums(self):
        game, _ = new_game()
        start = len(game.ledger)                                   # historical entries
        game.ask("Did anyone drop anything near your stall?")
        old = game.npcs["mara"].memory.get("m3").checksum()
        game.edit("m3", "I found nothing near my stall.")
        entry = game.ledger[-1]
        self.assertEqual((entry["op"], entry["actor"], entry["target"]), ("EDIT", "AGENT", "mara:m3"))
        self.assertEqual(entry["before"], old)
        self.assertNotEqual(entry["after"], old)
        self.assertEqual(len(game.ledger), start + 1)

    def test_restoring_original_text_passes_checksum(self):
        game, fake = new_game()
        game.ask("Did anyone drop anything near your stall?")
        m3 = game.npcs["mara"].memory.get("m3")
        original_text, original_facts = m3.text, dict(m3.facts)
        game.edit("m3", "I found nothing.")
        self.assertEqual(game.integrity()["altered"], 1)
        fake.facts = original_facts
        game.edit("m3", original_text)                             # put it back exactly
        self.assertEqual(game.integrity()["altered"], 0)

    def test_renn_edit_is_logged_unsigned(self):
        game, _ = new_game()
        while game.night < 3:
            game.ask("How's business?")
        self.assertTrue(any(e["actor"] == "UNSIGNED" for e in game.ledger))


class TestEndings(unittest.TestCase):
    def test_truth_needs_evidence(self):
        game, _ = new_game()
        answers = {"breach": "yes", "crosser": "ilo", "card": "renn", "culprit": "renn"}
        self.assertEqual(game.file_report(answers), "truth_partial")   # right names, no proof

    def test_full_truth_with_evidence(self):
        game, _ = new_game()
        game.clues = ["crosser", "ilo_letter", "blue_card", "renn_card", "district6_wipes"]
        answers = {"breach": "yes", "crosser": "ilo", "card": "renn", "culprit": "renn"}
        self.assertEqual(game.file_report(answers), "truth_full")

    def test_wrong_name(self):
        game, _ = new_game()
        answers = {"breach": "yes", "crosser": "teo", "card": "renn", "culprit": "renn"}
        self.assertEqual(game.file_report(answers), "truth_wrong")

    def test_lazy_cover_up_fails(self):
        game, _ = new_game()
        self.assertEqual(game.file_report({"breach": "no"}), "cover_sloppy")

    def test_clean_cover_up(self):
        game, _ = new_game()
        for n in game.npcs.values():                 # scrub every trace, consistently
            for m in n.memory.memories:
                for k in ("man_crossed_wall", "card_at_stall"):
                    if k in m.facts:
                        m.facts[k] = False
        self.assertEqual(game.file_report({"breach": "no"}), "cover_clean")


if __name__ == "__main__":
    unittest.main()
