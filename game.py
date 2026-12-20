"""The case: witnesses, time, clues, suspicion, Renn's moves, and the final report.

All game rules live here (no web code), so they're easy to test.
"""
import json
from pathlib import Path

from npc import NPC

CASE_DIR = Path(__file__).parent / "case"

HOURS = {"ask": 1, "edit": 2, "plant": 2, "forget": 1, "travel": 1}
TONE_SUSPICION = {"calm": 0, "wary": 6, "hostile": 12}
ASK_SUSPICION = 2          # every question makes a witness a little warier
BREAKING_SUSPICION = 8     # unstable minds get paranoid fast
GUARDED_AT = 60            # suspicion where witnesses start stonewalling
SHUTDOWN_AT = 100          # suspicion where they refuse to talk and report you
HEAT_PER_RENN_CLUE = 8     # Renn watches your scanner logs
HEAT_PER_NIGHT = 5
HEAT_SHUTDOWN = 20
HEAT_WARNING = 60
HEAT_RECALL = 100          # Renn pulls you off the case


class GameError(Exception):
    """A move the rules don't allow (shown to the player as a message)."""


class Game:
    def __init__(self, case_dir=CASE_DIR, client=None):
        case_dir = Path(case_dir)
        self.case = json.loads((case_dir / "case.json").read_text(encoding="utf-8"))
        self.npcs = {wid: NPC(case_dir / f"{wid}.json", client=client) for wid in self.case["witnesses"]}
        self.current = self.case["start_witness"]
        self.revealed = {wid: set(ids) for wid, ids in self.case["start_revealed"].items()}
        self.clues = []                 # clue ids in the order they were found
        self.suspicion = {wid: 0 for wid in self.npcs}
        self.shut_down = set()
        self.night = 1
        self.hours = self.case["hours_per_night"]
        self.heat = 0
        self.phase = "play"             # play -> report -> ended
        self.ending = None
        self.inbox = []                 # messages to show the player next
        self.notes = []                 # small notices for the page (e.g. a memory faded out)
        self.flags = set()
        # the fact vocabulary is fixed at the start, so editing a fact away doesn't make it unknowable
        self.start_keys = {k for n in self.npcs.values() for m in n.memory.memories for k in m.facts}
        # integrity: the checksum of every memory at the start of the case
        self.baseline = {(wid, m.id): m.checksum() for wid, n in self.npcs.items() for m in n.memory.memories}
        # the Bureau ledger: an append-only log of every write to any mind
        self.ledger = [{"seq": i, "when": h["when"], "actor": h["actor"], "op": h["op"],
                        "target": h["target"], "detail": h["detail"], "before": "", "after": ""}
                       for i, h in enumerate(self.case.get("history", []))]

    # ---------- helpers ----------
    @property
    def online(self):
        return any(n.client is not None for n in self.npcs.values())

    def fact_keys(self):
        now = {k for n in self.npcs.values() for m in n.memory.memories for k in m.facts}
        return sorted(self.start_keys | now)

    def is_unlocked(self, wid):
        rule = self.case.get("locked", {}).get(wid)
        return rule is None or any(c in self.clues for c in rule["needs_any"])

    def _require_play(self):
        if self.phase != "play":
            raise GameError("The case is closed for questioning. File your report.")

    def _npc(self):
        return self.npcs[self.current]

    def _clock(self):
        elapsed = self.case["hours_per_night"] - max(0, self.hours)
        return f"Night {self.night} · {elapsed:02d}h"

    def _log(self, actor, op, wid, mem, before="", after="", detail=""):
        self.ledger.append({"seq": len(self.ledger), "when": self._clock(), "actor": actor, "op": op,
                            "target": f"{wid}:{mem.id}" if mem else wid, "detail": detail,
                            "before": before, "after": after})

    def _evicted(self, wid, store):
        """Handle the memory an LRU-full mind just pushed out."""
        victim = store.last_evicted
        if not victim:
            return
        store.last_evicted = None
        seen = victim.id in self.revealed[wid]
        self.revealed[wid].discard(victim.id)
        self._log("LRU", "EVICT", wid, victim, victim.checksum(), "",
                  "least recently used, pushed out by a planted memory")
        name = self.npcs[wid].name
        self.notes.append(f"{name}'s mind was full. '{victim.title}' faded out to make room." if seen
                          else f"{name}'s mind was full. Something faded out before you ever saw it.")

    def _message(self, text, sender="Supervisor Renn"):
        self.inbox.append({"from": sender, "text": text})

    def _add_heat(self, amount):
        self.heat = min(100, self.heat + amount)
        if self.heat >= HEAT_WARNING and "heat60" not in self.flags:
            self.flags.add("heat60")
            self._message(self.case["messages"]["heat60"])
        if self.heat >= HEAT_RECALL and self.phase != "ended":
            self._end("recalled")

    def _reveal(self, wid, memories):
        """Surface memories on the scanner; any clue they carry pins to the board."""
        new_clues = []
        for m in memories:
            self.revealed[wid].add(m.id)
            if m.clue and m.clue not in self.clues:
                self.clues.append(m.clue)
                new_clues.append(m.clue)
                if m.clue in self.case["renn_clues"]:
                    self._add_heat(HEAT_PER_RENN_CLUE)
        return new_clues

    def _spend(self, action):
        self.hours -= HOURS[action]
        while self.hours <= 0 and self.phase == "play":
            self.night += 1
            if self.night > self.case["nights"]:
                self.hours = 0
                self.phase = "report"
                self._message("The audit starts at dawn. File your report.", sender="Bureau")
                return
            self.hours += self.case["hours_per_night"]
            self._start_night()

    def _start_night(self):
        msgs = self.case["messages"]
        self._add_heat(HEAT_PER_NIGHT)
        if self.night == 2:
            self._message(msgs["night2"])
        if self.night == 3:
            if "renn_card" in self.clues:
                # Renn hunts: he scrubs the archive before you can read it
                sela = self.npcs["sela"].memory
                victim = sela.get("s4")
                if victim and "s4" not in self.revealed["sela"]:
                    sela.forget("s4")
                    self._log("UNSIGNED", "ERASE", "sela", victim, victim.checksum(), "")
                self._message(msgs["night3_hunt"])
            else:
                # Renn tidies Mara himself: a memory edit you didn't make
                mara = self.npcs["mara"].memory
                victim = mara.get("m3")
                if victim:
                    before = victim.checksum()
                    mara.edit("m3", "I didn't find anything near my stall last week. Nothing at all.",
                              {"card_at_stall": False})
                    self._log("UNSIGNED", "EDIT", "mara", victim, before, victim.checksum())
                self._message(msgs["night3_tidy"])

    # ---------- player actions ----------
    def travel(self, wid):
        self._require_play()
        if wid not in self.npcs:
            raise GameError("No such witness.")
        if not self.is_unlocked(wid):
            raise GameError(self.case["locked"][wid]["hint"])
        if wid == self.current:
            return
        self.current = wid
        self._spend("travel")

    def ask(self, text):
        self._require_play()
        wid, npc = self.current, self._npc()
        if wid in self.shut_down:
            raise GameError(f"{npc.name} won't talk to you anymore.")
        mood = "guarded" if self.suspicion[wid] >= GUARDED_AT else "normal"
        answer, recalled = npc.reply(text, mood)
        new_clues = self._reveal(wid, recalled)
        npc.memory.touch({m.id for m in recalled})

        rise = ASK_SUSPICION + TONE_SUSPICION.get(npc.last_tone, 0)
        if npc.memory.stability_level() == "breaking":
            rise += BREAKING_SUSPICION
        self.suspicion[wid] = min(100, self.suspicion[wid] + rise)
        if self.suspicion[wid] >= SHUTDOWN_AT and wid not in self.shut_down:
            self.shut_down.add(wid)
            self._message(self.case["messages"]["shutdown"].format(name=npc.name), sender="Bureau")
            self._add_heat(HEAT_SHUTDOWN)

        self._spend("ask")
        return {"answer": answer, "recalled": [m.id for m in recalled], "new_clues": new_clues}

    def _check_editable(self, memory_id):
        if memory_id not in self.revealed[self.current]:
            raise GameError("That memory hasn't surfaced yet. Ask questions that bring it to mind.")
        if not self._npc().memory.get(memory_id):
            raise GameError("No memory with that id.")

    def edit(self, memory_id, text):
        self._require_play()
        self._check_editable(memory_id)
        mem = self._npc().memory.get(memory_id)
        before = mem.checksum()
        self._npc().bureau_edit(memory_id, text, keys=self.fact_keys())
        self._log("AGENT", "EDIT", self.current, mem, before, mem.checksum())
        self._spend("edit")

    def plant(self, text):
        self._require_play()
        mem, _ = self._npc().bureau_plant(text, keys=self.fact_keys())
        self.revealed[self.current].add(mem.id)
        self._log("AGENT", "PLANT", self.current, mem, "", mem.checksum())
        self._evicted(self.current, self._npc().memory)
        self._spend("plant")

    def forget(self, memory_id):
        self._require_play()
        self._check_editable(memory_id)
        npc = self._npc()
        mem = npc.memory.get(memory_id)
        npc.memory.forget(memory_id)
        npc.history = []
        self._log("AGENT", "ERASE", self.current, mem, mem.checksum(), "")
        self._spend("forget")

    def finish_early(self):
        """Skip straight to the audit."""
        self._require_play()
        self.phase = "report"

    # ---------- consistency across witnesses ----------
    def cross_conflicts(self):
        """Facts that two DIFFERENT witnesses remember differently (evidence of tampering)."""
        items = [(wid, m) for wid, n in self.npcs.items() for m in n.memory.memories]
        found = []
        for i, (wa, a) in enumerate(items):
            for wb, b in items[i + 1:]:
                if wa == wb:
                    continue
                keys = [k for k in a.facts if k in b.facts and a.facts[k] != b.facts[k]]
                if keys:
                    found.append({"a": f"{wa}:{a.id}", "b": f"{wb}:{b.id}", "keys": keys})
        return found

    def integrity(self):
        """Compare every memory's checksum with the start of the case."""
        now = {(wid, m.id): m.checksum() for wid, n in self.npcs.items() for m in n.memory.memories}
        altered = sum(1 for k, v in now.items() if k in self.baseline and v != self.baseline[k])
        planted = sum(1 for k in now if k not in self.baseline)
        missing = sum(1 for k in self.baseline if k not in now)
        return {"total": len(self.baseline), "altered": altered, "planted": planted, "missing": missing,
                "intact": len(self.baseline) - altered - missing}

    # ---------- the report ----------
    def file_report(self, answers):
        if self.phase == "ended":
            raise GameError("This case is already closed.")
        if answers.get("breach") == "no":
            remembers = any(m.facts.get("man_crossed_wall") or m.facts.get("card_at_stall")
                            for n in self.npcs.values() for m in n.memory.memories)
            broken = any(n.memory.stability_level() == "breaking" for n in self.npcs.values())
            clean = not remembers and not broken and not self.cross_conflicts()
            return self._end("cover_clean" if clean else "cover_sloppy")

        truth, support = self.case["truth"], self.case["support"]
        right = [q for q in truth if answers.get(q) == truth[q]]
        wrong = [q for q in truth if answers.get(q) not in (truth[q], "unknown", "nobody", None)]
        proven = [q for q in right
                  if all(any(c in self.clues for c in group) for group in support[q])]
        if wrong:
            return self._end("truth_wrong")
        if len(proven) == len(truth):
            return self._end("truth_full")
        return self._end("truth_partial")

    def _end(self, key):
        self.phase = "ended"
        self.ending = key
        return key

    # ---------- what the page needs ----------
    def state(self, recalled=None):
        npc = self._npc()
        store = npc.memory
        clashing = store.conflicting_ids()
        revealed = self.revealed[self.current]
        recalled = set(recalled or [])
        inbox, self.inbox = self.inbox, []
        notes, self.notes = self.notes, []
        fading = store.eviction_candidate() if store.is_full() else None
        clues = self.case["clues"]
        return {
            "case": {"id": self.case["id"], "title": self.case["title"], "briefing": self.case["briefing"]},
            "online": self.online,
            "phase": self.phase,
            "night": self.night,
            "nights": self.case["nights"],
            "hours": max(0, self.hours),
            "heat": self.heat,
            "witness": {
                "id": self.current, "name": npc.name, "location": npc.location,
                "stability": store.stability(), "level": store.stability_level(),
                "edit_count": store.edit_count, "suspicion": self.suspicion[self.current],
                "guarded": self.suspicion[self.current] >= GUARDED_AT,
                "shut_down": self.current in self.shut_down,
                "used": len(store.memories), "capacity": store.capacity,
                "fading_title": (fading.title if fading and fading.id in revealed else "a sealed memory") if fading else None,
            },
            "witnesses": [
                {"id": wid, "name": n.name, "location": n.location, "unlocked": self.is_unlocked(wid),
                 "suspicion": self.suspicion[wid], "shut_down": wid in self.shut_down}
                for wid, n in self.npcs.items()
            ],
            "memories": [
                {"id": m.id, "sealed": m.id not in revealed,
                 "title": m.title if m.id in revealed else "Sealed",
                 "icon": m.icon if m.id in revealed else "lock",
                 "text": m.text if m.id in revealed else "",
                 "importance": m.importance,
                 "altered": m.id in revealed and self.baseline.get((self.current, m.id)) != m.checksum(),
                 "checksum": m.checksum() if m.id in revealed else "",
                 "origin": self.baseline.get((self.current, m.id), "") if m.id in revealed else "",
                 "fading": fading is not None and m.id == fading.id,
                 "conflict": m.id in clashing and m.id in revealed,
                 "recalled": m.id in recalled,
                 "facts": m.facts if m.id in revealed else {}}
                for m in store.memories
            ],
            "conflicts": [{"a": a.id, "b": b.id, "keys": k} for a, b, k in store.find_conflicts()],
            "cross_conflicts": self.cross_conflicts(),
            "clues": [{"id": c, "renn": c in self.case["renn_clues"], **clues[c]} for c in self.clues],
            "clue_total": len(clues),
            "messages": inbox,
            "notes": notes,
            "ledger": self.ledger,
            "integrity": self.integrity(),
            "report": self.case["report"],
            "ending": ({"key": self.ending, **self.case["endings"][self.ending]} if self.ending else None),
        }
