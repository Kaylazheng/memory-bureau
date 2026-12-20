"""An NPC = persona + memory store + an LLM that speaks in character."""
import json
import os
import re
from pathlib import Path

from memory_store import MemoryStore

def load_dotenv(path=Path(__file__).parent / ".env"):
    """Read KEY=value lines from a .env file next to this code (no extra package needed).
    Values already set in the terminal win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip().removeprefix("export ").strip()
        os.environ.setdefault(key, value.strip().strip('"').strip("'"))


load_dotenv()

MODEL = "claude-haiku-5-5"   # cheap and fast; change if you use another model
HISTORY_TURNS = 6            # how many recent messages the NPC "hears" again
TONE_TAG = re.compile(r"\[\[\s*(calm|wary|hostile)\s*\]\]", re.IGNORECASE)

MOOD = {
    "stable": "You feel normal and fairly sure of what you remember.",
    "shaky": ("Something feels off in your head. You hesitate, your story has small gaps, "
              "and you sometimes start to say something and then correct yourself."),
    "breaking": ("Your memories don't fit together and it scares you. You get defensive and "
                 "suspicious of whoever is questioning you, and you may accuse them of messing "
                 "with your head."),
}


GUARDED = ("You don't trust this agent anymore. Keep your answers short and guarded. "
           "You may refuse to talk about anything that could get you or people you care about in trouble.")


class NPC:
    def __init__(self, path, client=None):
        self.path = Path(path)
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.id = data.get("id", self.path.stem)
        self.name = data["name"]
        self.location = data.get("location", "")
        self.persona = data["persona"]
        self.memory = MemoryStore.from_list(data["memories"], data.get("edit_count", 0), data.get("capacity"))
        self.history = []  # [{"role": "user"/"assistant", "content": "..."}]

        self.last_tone = "calm"
        self.client = client   # a shared client can be passed in; otherwise make one if there's a key
        # MEMORY_BUREAU_OFFLINE=1 forces offline mode (the tests use this so they never cost money)
        if client is None and os.environ.get("ANTHROPIC_API_KEY") and not os.environ.get("MEMORY_BUREAU_OFFLINE"):
            import anthropic
            self.client = anthropic.Anthropic()

    def save(self):
        data = {
            "id": self.id,
            "name": self.name,
            "location": self.location,
            "persona": self.persona,
            "edit_count": self.memory.edit_count,
            "capacity": self.memory.capacity,
            "memories": self.memory.to_list(),
        }
        self.path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    # ---------- LLM helpers ----------
    def _ask(self, system, messages, max_tokens=1000):
        response = self.client.messages.create(
            model=MODEL, max_tokens=max_tokens, system=system, messages=messages,
        )
        # responses can include "thinking" blocks, so keep only the text blocks
        return "".join(b.text for b in response.content if b.type == "text").strip()

    def extract_facts(self, text, keys=None):
        """Ask the LLM which known facts a new memory text claims. Returns a dict.
        keys: the fact keys to look for (defaults to this NPC's own keys)."""
        keys = sorted(keys) if keys else self.memory.known_fact_keys()
        if self.client is None or not keys:
            return {}
        system = (
            "You label memories with facts. You will get a list of fact keys and one memory. "
            "Return ONLY a JSON object mapping each key that the memory clearly says something "
            "about to true or false. Leave out keys the memory doesn't mention. No other text."
        )
        prompt = f"Fact keys: {', '.join(keys)}\n\nMemory: {text}"
        raw = self._ask(system, [{"role": "user", "content": prompt}], max_tokens=500)
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if not match:
            return {}
        try:
            facts = json.loads(match.group(0))
        except json.JSONDecodeError:
            return {}
        # only keep known keys with true/false values, so comparisons stay meaningful
        return {k: v for k, v in facts.items() if k in keys and isinstance(v, bool)}

    # ---------- Bureau actions ----------
    def bureau_edit(self, memory_id, text, facts=None, keys=None):
        self.history = []   # edited minds forget the conversation too
        if facts is None:
            facts = self.extract_facts(text, keys)
        mem = self.memory.edit(memory_id, text, facts)
        return mem, (self.memory.conflicts_for(memory_id) if mem else [])

    def bureau_plant(self, text, facts=None, keys=None):
        self.history = []   # edited minds forget the conversation too
        if facts is None:
            facts = self.extract_facts(text, keys)
        mem = self.memory.plant(text, facts)
        return mem, self.memory.conflicts_for(mem.id)

    # ---------- talking ----------
    def build_system_prompt(self, recalled, mood="normal"):
        level = self.memory.stability_level()

        # if a recalled memory contradicts another one, she "remembers" both and feels the clash
        recalled_ids = {m.id for m in recalled}
        clashes = [(a, b) for a, b, _ in self.memory.find_conflicts()
                   if a.id in recalled_ids or b.id in recalled_ids]
        for a, b in clashes:
            for m in (a, b):
                if m.id not in recalled_ids:
                    recalled.append(m)
                    recalled_ids.add(m.id)

        memory_lines = "\n".join(f"- {m.text}" for m in recalled) or "- (nothing comes to mind)"
        clash_lines = ""
        if clashes:
            clash_lines = "\nThese memories don't fit together, and part of you notices:\n" + "\n".join(
                f'- "{a.text}" vs "{b.text}"' for a, b in clashes) + "\n"

        return (
            f"You are {self.name}. {self.persona}\n\n"
            "These are the ONLY things you remember that relate to what you're being asked:\n"
            f"{memory_lines}\n{clash_lines}\n"
            f"How you feel right now: {MOOD[level]}\n"
            + (f"{GUARDED}\n" if mood == "guarded" else "")
            + "\nRules:\n"
            "- Answer in character, in 1-3 short sentences, like a real person talking.\n"
            "- Only use facts from your memories above. If they don't cover it, say you "
            "don't remember, or dodge the question in character. Never invent new facts.\n"
            "- Never mention being an AI, a prompt, or a 'memory list'.\n"
            "- After your reply, on its own line, add exactly one tag for how you now feel about the agent: "
            "[[calm]], [[wary]] or [[hostile]]. Get wary if they pry into things that could get you in trouble "
            "or seem to know things they shouldn't. Get hostile if they threaten or accuse you."
        )

    def reply(self, player_text, mood="normal"):
        recalled = self.memory.search(player_text, k=3, require_match=True)
        self.last_tone = "calm"

        if self.client is None:
            # offline mode: no API key, just show what the NPC would recall
            return "[offline] would recall: " + " | ".join(m.text for m in recalled), recalled

        system = self.build_system_prompt(recalled, mood)
        messages = self.history[-HISTORY_TURNS:] + [{"role": "user", "content": player_text}]
        raw = self._ask(system, messages)
        tones = TONE_TAG.findall(raw)
        self.last_tone = tones[-1].lower() if tones else "calm"
        answer = TONE_TAG.sub("", raw).strip() or "...(no answer, just a long stare)"

        self.history.append({"role": "user", "content": player_text})
        self.history.append({"role": "assistant", "content": answer})
        return answer, recalled
