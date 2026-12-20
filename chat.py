"""Terminal version of the Memory Bureau. Talk to an NPC, then edit her memories.

Run:  python chat.py            (uses npcs/mara.json)
      python chat.py npcs/other.json
"""
import sys

from npc import NPC

HELP = """
Bureau commands:
  /memories              show the NPC's memory file (with facts and conflicts)
  /status                show stability and any contradictions
  /plant <text>          insert a fake memory
  /edit <id> <text>      rewrite a memory (e.g. /edit m3 I saw nobody that night)
  /forget <id>           delete a memory
  /why                   show which memories she used for her last answer
  /save                  save edits to the NPC's file
  /help                  show this list
  /quit                  leave

Facts are read from your text automatically. To set them yourself (or in offline
mode), add them after a | sign:
  /edit m2 I closed early that night. | saw_man_at_wall=false, at_stall_tuesday_night=false
Anything else = talk to the NPC.
"""


def parse_facts(text):
    """Split 'memory text | key=value, key=value' into (text, facts or None)."""
    if "|" not in text:
        return text.strip(), None
    body, _, fact_part = text.partition("|")
    facts = {}
    for pair in fact_part.split(","):
        key, _, value = pair.partition("=")
        if key.strip():
            facts[key.strip()] = value.strip().lower() in ("true", "yes", "1")
    return body.strip(), facts


def show_status(npc):
    store = npc.memory
    print(f"\n  STABILITY: {store.stability()}/100 ({store.stability_level().upper()})"
          f"   edits so far: {store.edit_count}")
    conflicts = store.find_conflicts()
    if not conflicts:
        print("  No contradictions detected.\n")
        return
    for a, b, keys in conflicts:
        print(f"  ! {a.id} contradicts {b.id} on: {', '.join(keys)}")
    print()


def show_memories(npc):
    clashing = npc.memory.conflicting_ids()
    print(f"\n--- MEMORY FILE: {npc.name} ---")
    for m in npc.memory.memories:
        tags = ("  [ALTERED]" if m.planted else "") + ("  [CONFLICT]" if m.id in clashing else "")
        print(f"  {m.id:>4}  (imp {m.importance})  {m.text}{tags}")
        if m.facts:
            facts = ", ".join(f"{k}={str(v).lower()}" for k, v in m.facts.items())
            print(f"        facts: {facts}")
    show_status(npc)


def report_edit(npc, mem, conflicts, verb):
    facts = ", ".join(f"{k}={str(v).lower()}" for k, v in mem.facts.items()) or "none"
    print(f"  {verb} {mem.id}  (facts: {facts})")
    if not mem.facts and npc.client is None:
        print("  (offline: no facts read from text, add them after a | sign)")
    for a, b, keys in conflicts:
        other = b if a.id == mem.id else a
        print(f"  ! WARNING: contradicts {other.id} on {', '.join(keys)}: \"{other.text}\"")
    show_status(npc)


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "npcs/mara.json"
    npc = NPC(path)
    last_recalled = []

    print(f"\nMEMORY BUREAU // field terminal\nSubject: {npc.name}")
    if npc.client is None:
        print("(No ANTHROPIC_API_KEY found: running in offline mode, retrieval only.)")
    print(HELP)

    while True:
        try:
            line = input("you > ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not line:
            continue

        cmd, _, rest = line.partition(" ")
        if cmd == "/quit":
            break
        elif cmd == "/help":
            print(HELP)
        elif cmd == "/memories":
            show_memories(npc)
        elif cmd == "/status":
            show_status(npc)
        elif cmd == "/plant" and rest:
            text, facts = parse_facts(rest)
            mem, conflicts = npc.bureau_plant(text, facts)
            report_edit(npc, mem, conflicts, "planted")
        elif cmd == "/edit":
            mem_id, _, body = rest.partition(" ")
            text, facts = parse_facts(body)
            if not text or not npc.memory.get(mem_id):
                print("  usage: /edit <id> <new text>   (check ids with /memories)")
                continue
            mem, conflicts = npc.bureau_edit(mem_id, text, facts)
            report_edit(npc, mem, conflicts, "edited")
        elif cmd == "/forget":
            m = npc.memory.forget(rest)
            if m:
                print(f"  erased {m.id}: {m.text}")
                show_status(npc)
            else:
                print("  no memory with that id")
        elif cmd == "/why":
            for m in last_recalled:
                print(f"  {m.id}: {m.text}")
        elif cmd == "/save":
            npc.save()
            print(f"  saved to {npc.path}")
        elif cmd.startswith("/"):
            print("  unknown command, try /help")
        else:
            try:
                answer, last_recalled = npc.reply(line)
            except Exception as e:  # e.g. network or API key problems
                print(f"  (couldn't reach the model: {e})\n")
                continue
            print(f"{npc.name} > {answer}\n")


if __name__ == "__main__":
    main()
