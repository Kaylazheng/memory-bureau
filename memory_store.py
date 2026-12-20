"""Memory store for one NPC: holds memories, finds relevant ones, and checks consistency.

Each memory has plain text (what the NPC "remembers") and a few simple facts,
e.g. {"saw_man_at_wall": true}. Two memories conflict when they share a fact
key but disagree on the value. Conflicts and tampering lower the NPC's stability.

Retrieval v1 uses TF-IDF + cosine similarity (scikit-learn).
"""
import hashlib
import json
import re
from dataclasses import dataclass, field, asdict
from datetime import datetime

from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

EDIT_PENALTY = 5        # every Bureau edit/plant/forget stresses the mind a little
CONFLICT_PENALTY = 25   # every pair of contradicting memories hurts a lot
STABLE_MIN = 80         # stability >= 80 -> "stable"
SHAKY_MIN = 50          # 50-79 -> "shaky", below 50 -> "breaking"


def _stem(word):
    """Tiny stemmer so 'dropped', 'drops' and 'drop' match."""
    for suffix in ("ing", "ed", "es", "s"):
        if len(word) > len(suffix) + 2 and word.endswith(suffix):
            word = word[: -len(suffix)]
            if len(word) > 3 and word[-1] == word[-2] and word[-1] not in "aeiouls":
                word = word[:-1]          # dropp -> drop
            break
    return word


def _tokens(text):
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [_stem(w) for w in words if w not in ENGLISH_STOP_WORDS and len(w) > 1]


def _now():
    return datetime.now().isoformat(timespec="seconds")


@dataclass
class Memory:
    id: str
    text: str
    importance: int = 5        # 1-10, how much this memory matters to the NPC
    planted: bool = False      # True if the Bureau inserted or altered it
    created: str = field(default_factory=_now)
    facts: dict = field(default_factory=dict)   # simple facts this memory claims
    title: str = ""            # short card title for the web UI
    icon: str = ""             # icon name for the web UI
    clue: str = ""             # evidence-board clue this memory reveals when it surfaces
    tags: str = ""             # hidden extra words that help questions find this memory
    last_used: int = 0         # logical clock tick of the last time this memory was recalled or written

    def checksum(self):
        """Short hash of what the memory says. If the content changes, the hash changes."""
        payload = json.dumps({"text": self.text, "facts": self.facts}, sort_keys=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:8]


class MemoryStore:
    def __init__(self, memories=None, edit_count=0, capacity=None):
        self.memories = memories or []
        self.edit_count = edit_count
        self.capacity = capacity          # None = unlimited; otherwise an LRU-limited mind
        self.clock = max((m.last_used for m in self.memories), default=0)
        self.last_evicted = None

    # ---------- LRU ----------
    def touch(self, ids):
        """Mark memories as just used (recalled or written)."""
        self.clock += 1
        for m in self.memories:
            if m.id in ids:
                m.last_used = self.clock

    def is_full(self):
        return self.capacity is not None and len(self.memories) >= self.capacity

    def eviction_candidate(self, exclude=()):
        """Least recently used memory; ties go to the least important one."""
        pool = [m for m in self.memories if m.id not in exclude]
        return min(pool, key=lambda m: (m.last_used, m.importance)) if pool else None

    # ---------- retrieval ----------
    def search(self, query, k=3, require_match=False):
        """Return the k memories most relevant to the query.
        require_match=True only returns memories that share words with the query
        (so vague small talk doesn't dig up secrets)."""
        if not self.memories:
            return []
        texts = [f"{m.text} {m.tags}" for m in self.memories]
        try:
            vectorizer = TfidfVectorizer(tokenizer=_tokens, token_pattern=None, lowercase=False)
            matrix = vectorizer.fit_transform(texts + [query])
            sims = cosine_similarity(matrix[-1], matrix[:-1])[0]
        except ValueError:
            # query had no usable words (e.g. "hi") -> fall back to importance only
            sims = [0.0] * len(self.memories)
        scored = [(sim + 0.02 * m.importance, m) for sim, m in zip(sims, self.memories)
                  if sim > 0 or not require_match]
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [m for _, m in scored[:k]]

    # ---------- consistency ----------
    def known_fact_keys(self):
        return sorted({key for m in self.memories for key in m.facts})

    def find_conflicts(self):
        """Return a list of (memory_a, memory_b, [keys they disagree on])."""
        conflicts = []
        for i, a in enumerate(self.memories):
            for b in self.memories[i + 1:]:
                keys = [k for k in a.facts if k in b.facts and a.facts[k] != b.facts[k]]
                if keys:
                    conflicts.append((a, b, keys))
        return conflicts

    def conflicts_for(self, memory_id):
        return [c for c in self.find_conflicts() if memory_id in (c[0].id, c[1].id)]

    def conflicting_ids(self):
        return {m.id for a, b, _ in self.find_conflicts() for m in (a, b)}

    def stability(self):
        score = 100 - EDIT_PENALTY * self.edit_count - CONFLICT_PENALTY * len(self.find_conflicts())
        return max(0, score)

    def stability_level(self):
        s = self.stability()
        if s >= STABLE_MIN:
            return "stable"
        if s >= SHAKY_MIN:
            return "shaky"
        return "breaking"

    # ---------- Bureau edits ----------
    def _next_id(self):
        nums = [int(m.id[1:]) for m in self.memories if m.id[1:].isdigit()]
        return f"m{max(nums, default=0) + 1}"

    def get(self, memory_id):
        return next((m for m in self.memories if m.id == memory_id), None)

    def plant(self, text, facts=None, importance=7):
        mem = Memory(id=self._next_id(), text=text, importance=importance,
                     planted=True, facts=facts or {}, title="Planted", icon="seed")
        self.memories.append(mem)
        self.touch({mem.id})
        self.edit_count += 1
        # over capacity: push out the least recently used memory (never the one just planted)
        self.last_evicted = None
        if self.capacity is not None and len(self.memories) > self.capacity:
            victim = self.eviction_candidate(exclude={mem.id})
            self.memories.remove(victim)
            self.last_evicted = victim
        return mem

    def edit(self, memory_id, new_text, facts=None):
        mem = self.get(memory_id)
        if mem:
            mem.text = new_text
            mem.facts = facts or {}
            mem.tags = ""       # old search words no longer fit the new memory
            mem.planted = True  # an edited memory is no longer fully "real"
            self.touch({mem.id})
            self.edit_count += 1
        return mem

    def forget(self, memory_id):
        mem = self.get(memory_id)
        if mem:
            self.memories.remove(mem)
            self.edit_count += 1
        return mem

    # ---------- saving / loading ----------
    def to_list(self):
        return [asdict(m) for m in self.memories]

    @classmethod
    def from_list(cls, items, edit_count=0, capacity=None):
        return cls([Memory(**item) for item in items], edit_count, capacity)
