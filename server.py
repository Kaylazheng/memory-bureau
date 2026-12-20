"""Web backend for Memory Bureau.

Run locally:  uvicorn server:app --reload
Then open:    http://127.0.0.1:8000

Every visitor gets their own session with a fresh copy of the NPC, so players
never overwrite each other. Sessions live in memory (they reset if the server
restarts), which is fine for a demo.
"""
import logging
import os
import time
import uuid
from datetime import date
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from npc import NPC

BASE = Path(__file__).parent
NPC_FILE = BASE / "npcs" / "mara.json"

MAX_SESSIONS = 500     # oldest sessions are dropped after this
MAX_LLM_CALLS = 40     # per session: protects your API credit on a public link
MAX_TEXT = 300         # max characters per message or memory
DAILY_LLM_CALLS = int(os.environ.get("DAILY_LLM_CALLS", "500"))  # cap for the whole site per day

app = FastAPI(title="Memory Bureau")
log = logging.getLogger("uvicorn.error")  # shows up in the terminal / Render logs
sessions = {}  # session_id -> {"npc": NPC, "llm_calls": int, "last_seen": float}
daily = {"day": date.today(), "calls": 0}


# ---------- request bodies ----------
class SessionIn(BaseModel):
    session_id: str


class ChatIn(SessionIn):
    message: str = Field(min_length=1, max_length=MAX_TEXT)


class EditIn(SessionIn):
    memory_id: str
    text: str = Field(min_length=1, max_length=MAX_TEXT)


class PlantIn(SessionIn):
    text: str = Field(min_length=1, max_length=MAX_TEXT)


class ForgetIn(SessionIn):
    memory_id: str


# ---------- helpers ----------
def new_session():
    if len(sessions) >= MAX_SESSIONS:
        oldest = min(sessions, key=lambda k: sessions[k]["last_seen"])
        del sessions[oldest]
    session_id = uuid.uuid4().hex
    sessions[session_id] = {"npc": NPC(NPC_FILE), "llm_calls": 0, "last_seen": time.time()}
    return session_id


def get_session(session_id):
    session = sessions.get(session_id)
    if session is None:
        raise HTTPException(404, "Session expired. Start a new case.")
    session["last_seen"] = time.time()
    return session


def use_llm(session):
    """Count one model call, or refuse if this session is out of budget."""
    if session["npc"].client is None:
        return  # offline mode costs nothing
    if daily["day"] != date.today():
        daily["day"], daily["calls"] = date.today(), 0
    if daily["calls"] >= DAILY_LLM_CALLS:
        raise HTTPException(429, "The Bureau is closed for the night. Come back tomorrow.")
    if session["llm_calls"] >= MAX_LLM_CALLS:
        raise HTTPException(429, "Interview budget used up for this case. Start a new case.")
    session["llm_calls"] += 1
    daily["calls"] += 1


def state(session, recalled=None):
    npc = session["npc"]
    store = npc.memory
    clashing = store.conflicting_ids()
    return {
        "name": npc.name,
        "online": npc.client is not None,
        "stability": store.stability(),
        "level": store.stability_level(),
        "edit_count": store.edit_count,
        "budget_left": max(0, MAX_LLM_CALLS - session["llm_calls"]),
        "memories": [
            {
                "id": m.id,
                "title": m.title or m.id.upper(),
                "icon": m.icon or "seed",
                "text": m.text,
                "importance": m.importance,
                "altered": m.planted,
                "conflict": m.id in clashing,
                "facts": m.facts,
            }
            for m in store.memories
        ],
        "conflicts": [
            {"a": a.id, "b": b.id, "keys": keys} for a, b, keys in store.find_conflicts()
        ],
        "recalled": [m.id for m in recalled] if recalled else [],
    }


# ---------- API ----------
@app.post("/api/session")
def create_session():
    session_id = new_session()
    return {"session_id": session_id, "state": state(sessions[session_id])}


@app.get("/api/state")
def get_state(session_id: str):
    return state(get_session(session_id))


@app.post("/api/chat")
def chat(body: ChatIn):
    session = get_session(body.session_id)
    use_llm(session)
    try:
        answer, recalled = session["npc"].reply(body.message)
    except Exception as e:
        log.error("Model call failed: %s: %s", type(e).__name__, e)
        raise HTTPException(502, "Couldn't reach the model. Try again in a moment.")
    return {"answer": answer, "state": state(session, recalled)}


@app.post("/api/edit")
def edit(body: EditIn):
    session = get_session(body.session_id)
    if not session["npc"].memory.get(body.memory_id):
        raise HTTPException(404, "No memory with that id.")
    use_llm(session)
    try:
        session["npc"].bureau_edit(body.memory_id, body.text)
    except Exception as e:
        log.error("Model call failed: %s: %s", type(e).__name__, e)
        raise HTTPException(502, "Couldn't reach the model. Try again in a moment.")
    return {"state": state(session)}


@app.post("/api/plant")
def plant(body: PlantIn):
    session = get_session(body.session_id)
    use_llm(session)
    try:
        session["npc"].bureau_plant(body.text)
    except Exception as e:
        log.error("Model call failed: %s: %s", type(e).__name__, e)
        raise HTTPException(502, "Couldn't reach the model. Try again in a moment.")
    return {"state": state(session)}


@app.post("/api/forget")
def forget(body: ForgetIn):
    session = get_session(body.session_id)
    if not session["npc"].memory.forget(body.memory_id):
        raise HTTPException(404, "No memory with that id.")
    session["npc"].history = []  # erased minds forget the conversation too
    return {"state": state(session)}


# ---------- web page ----------
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")


@app.get("/")
def index():
    return FileResponse(BASE / "static" / "index.html")