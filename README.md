# Memory Bureau

A narrative game where NPCs are LLM characters driven by an editable memory store.
You're a Bureau agent: interview witnesses, then open their memory files and change what they remember.

**Play it:** https://memory-bureau.onrender.com/

## Setup

```bash
python -m pip install -r requirements.txt
export ANTHROPIC_API_KEY=your_key_here      # Windows PowerShell: $env:ANTHROPIC_API_KEY="your_key_here"
```

**Web version:** `uvicorn server:app --reload`, then open http://127.0.0.1:8000

**Terminal version:** `python chat.py`

Without an API key it runs in offline mode and just shows which memories the NPC would recall.
That's useful for testing retrieval for free.

## Try this

1. Ask Mara: `did you see anything strange at the wall?`
2. `/memories` to open her file
3. `/edit m2 Last Tuesday I closed early and saw nothing at the wall.`
4. Ask her the same question again and see how her story changes.
5. `/memories` again: m2 and m3 are now flagged `[CONFLICT]` and her stability dropped to SHAKY.
6. Ask `did anyone drop anything near your stall?` and watch her get confused.
7. Fix it properly: `/edit m3 I found a blue access card on the street and hid it in my rice tin.` and stability goes back to STABLE.

## Contradiction system

Every memory has a few simple facts (e.g. `saw_man_at_wall: true`). When you edit or plant a memory,
the LLM reads which facts your new text claims, then plain Python compares facts across memories.
Two memories that disagree on a fact are a contradiction.

Stability = 100 - 5 per Bureau edit - 25 per contradiction.
80+ is STABLE, 50-79 is SHAKY (she hesitates and corrects herself), below 50 is BREAKING (she gets
suspicious and may accuse you). Careful edits keep witnesses stable; sloppy ones break them.

You can also set facts by hand (handy in offline mode):
`/edit m2 I closed early. | saw_man_at_wall=false, at_stall_tuesday_night=false`

Run the tests with `python -m unittest -v`.

## How it works

- `memory_store.py`: memories, retrieval (TF-IDF + cosine similarity, weighted by importance), contradiction checks and stability
- `npc.py`: reads facts from new memories, builds the prompt from persona + recalled memories + any clashes + mood, calls the LLM
- `test_memory_store.py`: unit tests
- `server.py`: FastAPI backend; each visitor gets their own session and a per-session limit on model calls
- `static/index.html`: the game page: rainy city scene drawn on a canvas, memory cards, dialogue box, stability HUD
- `chat.py`: terminal loop with Bureau commands
- `test_server.py`: API tests (run offline, no API key needed)
- `npcs/*.json`: one file per character

## Deploy (Render)

1. New > Web Service on render.com, connect this GitHub repo
2. Build command: `pip install -r requirements.txt`
3. Start command: `uvicorn server:app --host 0.0.0.0 --port $PORT`
4. Environment variable: `ANTHROPIC_API_KEY` = your key

## Next steps

- Swap TF-IDF for real embeddings
- Write the full case with 3-4 NPCs
