# Memory Bureau

A detective game where every witness is an LLM-powered character driven by an editable memory store.

You're an agent of the Memory Bureau in a future city split into sealed districts. Last Tuesday someone crossed the east wall, and your supervisor, Renn, wants the report to say nothing happened. Interview three witnesses, surface their buried memories, rewrite or erase what they remember, and decide: bury the breach, or expose what the Bureau is hiding.

**Play it:** https://memory-bureau.onrender.com/

## How it plays

- **Sealed memories.** Each witness's memories start locked. Questions that relate to a memory bring it to the surface on your scanner, and then you can read, rewrite, erase, or plant memories.
- **Contradictions.** Every memory carries simple facts (e.g. `man_crossed_wall: true`). Edits that clash with a witness's other memories make them unstable; edits that clash with *another* witness's memories leave evidence of tampering.
- **Witnesses fight back.** Each witness tracks how suspicious they are of you. Push too hard and they turn guarded, then refuse to talk and report you.
- **Evidence board.** Surfaced memories pin clues to your board. Some clues point at Renn, and he notices.
- **Three nights.** Questions, edits and travel cost hours. Renn makes his own moves each night, including editing witnesses himself.
- **The report.** Cover it up (only works if every story is clean and consistent) or name who crossed, whose card it was, and who's behind it (only works if your board can prove it). Six endings.

## Memory systems ideas behind the game

- **Replicas and consistency.** Each witness holds their own copy of what happened on Tuesday night. Editing one witness without the others leaves the copies disagreeing, and the game detects that like a consistency check across replicas.
- **LRU eviction.** Each mind has a fixed number of memory slots and starts full. Recalling a memory marks it as recently used; planting a new one evicts the least recently used memory (ties go to the least important). The card that will go next is shown as *fading*.
- **Append-only ledger with checksums.** Every write (edit, plant, erase, eviction, and Renn's unsigned edits) is logged with the memory's SHA-256-based checksum before and after. "Altered" is decided by comparing a memory's current checksum with its original, so restoring the exact original content passes the integrity check again. The final audit reports how many original memories are intact, altered, missing or planted.

## How it works

- `memory_store.py`: memories, retrieval (TF-IDF with a small stemmer and hidden keywords), contradiction checks, stability, LRU capacity, checksums
- `npc.py`: one character: persona + recalled memories + clashes + mood go into the prompt; the reply carries a hidden tone tag that drives suspicion; the LLM also labels facts in edited memories
- `game.py`: the case rules: time, sealed memories, clues, suspicion, cross-witness consistency, the ledger, integrity audit, Renn's moves, report scoring
- `case/`: the story as data: `case.json` (briefing, clues, report, endings) and one file per witness
- `server.py`: FastAPI backend, one game per visitor, per-game and daily limits on model calls
- `static/index.html`: the game page (rainy city drawn on a canvas, memory cards, evidence board)
- `chat.py`: terminal version for talking to one witness
- tests: `test_memory_store.py`, `test_game.py` (with a fake model), `test_server.py`. Run `python -m unittest -v`, no API key needed.

## Setup

```bash
python -m pip install -r requirements.txt
cp .env.example .env        # then put your Anthropic API key in .env
python -m uvicorn server:app --reload
```

Open http://127.0.0.1:8000. Without a key it runs in offline mode (witnesses don't speak, but you can see which memories would surface).

## Deploy (Render)

1. New > Web Service on render.com, connect this GitHub repo
2. Build command: `pip install -r requirements.txt`
3. Start command: `uvicorn server:app --host 0.0.0.0 --port $PORT`
4. Environment variable: `ANTHROPIC_API_KEY` = your key

## Next steps

- Swap TF-IDF for real embeddings
- Measure fact-extraction accuracy on a labelled set of memory edits
- Attention mechanic: hyperfocus vs. scattered interview modes
