"""Tests for memory retrieval and the contradiction system. Run: python -m unittest -v"""
import unittest

from memory_store import Memory, MemoryStore


def make_store():
    return MemoryStore([
        Memory("m1", "I saw a man in a grey coat climb through the wall.",
               importance=9, facts={"saw_man_at_wall": True}),
        Memory("m2", "The man in the grey coat dropped a blue card. I hid it.",
               importance=8, facts={"saw_man_at_wall": True, "has_blue_card": True}),
        Memory("m3", "My brother lives in District 6.", facts={"brother_in_district_6": True}),
    ])


class TestRetrieval(unittest.TestCase):
    def test_finds_relevant_memory(self):
        store = make_store()
        top = store.search("tell me about your brother", k=1)
        self.assertEqual(top[0].id, "m3")

    def test_require_match_ignores_small_talk(self):
        store = make_store()
        self.assertEqual(store.search("how are you holding up?", require_match=True), [])

    def test_no_usable_words_falls_back_to_importance(self):
        store = make_store()
        top = store.search("hi", k=1)
        self.assertEqual(top[0].id, "m1")


class TestContradictions(unittest.TestCase):
    def test_untouched_store_is_stable(self):
        store = make_store()
        self.assertEqual(store.find_conflicts(), [])
        self.assertEqual(store.stability(), 100)
        self.assertEqual(store.stability_level(), "stable")

    def test_sloppy_edit_creates_conflict(self):
        store = make_store()
        store.edit("m1", "I saw nothing at the wall.", {"saw_man_at_wall": False})
        conflicts = store.find_conflicts()
        self.assertEqual(len(conflicts), 1)
        self.assertEqual({conflicts[0][0].id, conflicts[0][1].id}, {"m1", "m2"})
        self.assertEqual(conflicts[0][2], ["saw_man_at_wall"])
        self.assertEqual(store.stability(), 70)   # 100 - 5 (edit) - 25 (conflict)
        self.assertEqual(store.stability_level(), "shaky")

    def test_careful_edit_stays_stable(self):
        store = make_store()
        store.edit("m1", "I saw nothing at the wall.", {"saw_man_at_wall": False})
        store.edit("m2", "I found a blue card on the street. I hid it.",
                   {"saw_man_at_wall": False, "has_blue_card": True})
        self.assertEqual(store.find_conflicts(), [])
        self.assertEqual(store.stability(), 90)
        self.assertEqual(store.stability_level(), "stable")

    def test_forgetting_resolves_conflict_but_still_costs(self):
        store = make_store()
        store.edit("m1", "I saw nothing at the wall.", {"saw_man_at_wall": False})
        store.forget("m2")
        self.assertEqual(store.find_conflicts(), [])
        self.assertEqual(store.stability(), 90)

    def test_many_sloppy_edits_break_the_npc(self):
        store = make_store()
        store.edit("m1", "I saw nothing at the wall.", {"saw_man_at_wall": False})
        store.plant("I have no brother.", {"brother_in_district_6": False})
        self.assertEqual(store.stability_level(), "breaking")   # 100 - 10 - 50 = 40

    def test_round_trip_keeps_facts(self):
        store = make_store()
        store.edit("m1", "I saw nothing.", {"saw_man_at_wall": False})
        copy = MemoryStore.from_list(store.to_list(), store.edit_count)
        self.assertEqual(copy.stability(), store.stability())
        self.assertEqual(copy.get("m1").facts, {"saw_man_at_wall": False})


if __name__ == "__main__":
    unittest.main()
