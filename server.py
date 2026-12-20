"""Web backend for Memory Bureau.

Run locally:  python -m uvicorn server:app --reload
Then open:    http://127.0.0.1:8000

Every visitor gets their own Game (a fresh copy of the case), so players never
overwrite each other. Games live in memory and reset if the server restarts.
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

from game import Game, GameError

BASE = Path(__file__).parent

MAX_SESSIONS = 500     # oldest games are dropped after this
MAX_LLM_CALLS = 70     # per game: protects your API credit on a public link
MAX_TEXT = 300         # max characters per message or memory
DAILY_LLM_CALLS = int(os.environ.get("DAILY_LLM_CALLS", "800"))  # cap for the whole site per day

app = FastAPI(title="Memory Bureau")
log = logging.getLogger("uvicorn.error")  # shows up in the terminal / Render logs
sessions = {}  # session_id -> {"game": Game, "llm_calls": int, "last_seen": float}
daily = {"day": date.today(), "calls": 0}


# ---------- request bodies ----------
class SessionIn(BaseModel):
    session_id: str


class AskIn(SessionIn):
    message: str = Field(min_length=1, max_length=MAX_TEXT)


class TravelIn(SessionIn):
    witness: str


class EditIn(SessionIn):
    memory_id: str
    text: str = Field(min_length=1, max_length=MAX_TEXT)


class PlantIn(SessionIn):
    text: str = Field(min_length=1, max_length=MAX_TEXT)


class ForgetIn(SessionIn):
    memory_id: str


class ReportIn(SessionIn):
    answers: dict[str, str]


# ---------- helpers ----------
def new_session():
    if len(sessions) >= MAX_SESSIONS:
        oldest = min(sessions, key=lambda k: sessions[k]["last_seen"])
        del sessions[oldest]
    session_id = uuid.uuid4().hex
    sessions[session_id] = {"game": Game(), "llm_calls": 0, "last_seen": time.time()}
    return session_id


def get_session(session_id):
    session = sessions.get(session_id)
    if session is None:
        raise HTTPException(404, "Session expired. Start a new case.")
    session["last_seen"] = time.time()
    return session


def use_llm(session):
    """Count one model call, or refuse if over budget."""
    if not session["game"].online:
        return  # offline mode costs nothing
    if daily["day"] != date.today():
        daily["day"], daily["calls"] = date.today(), 0
    if daily["calls"] >= DAILY_LLM_CALLS:
        raise HTTPException(429, "The Bureau is closed for the night. Come back tomorrow.")
    if session["llm_calls"] >= MAX_LLM_CALLS:
        raise HTTPException(429, "Interview budget used up for this case. Start a new case.")
    session["llm_calls"] += 1
    daily["calls"] += 1


def play(session, action, uses_llm=True):
    """Run one game action, turning rule errors and model errors into friendly messages."""
    if uses_llm:
        use_llm(session)
    try:
        return action()
    except GameError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        log.error("Model call failed: %s: %s", type(e).__name__, e)
        raise HTTPException(502, "Couldn't reach the model. Try again in a moment.")


def state(session, recalled=None):
    st = session["game"].state(recalled)
    st["budget_left"] = max(0, MAX_LLM_CALLS - session["llm_calls"])
    return st


# ---------- API ----------
@app.post("/api/session")
def create_session():
    session_id = new_session()
    return {"session_id": session_id, "state": state(sessions[session_id])}


@app.get("/api/state")
def get_state(session_id: str):
    return state(get_session(session_id))


@app.post("/api/ask")
def ask(body: AskIn):
    session = get_session(body.session_id)
    result = play(session, lambda: session["game"].ask(body.message))
    return {"answer": result["answer"], "new_clues": result["new_clues"],
            "state": state(session, result["recalled"])}


@app.post("/api/travel")
def travel(body: TravelIn):
    session = get_session(body.session_id)
    play(session, lambda: session["game"].travel(body.witness), uses_llm=False)
    return {"state": state(session)}


@app.post("/api/edit")
def edit(body: EditIn):
    session = get_session(body.session_id)
    play(session, lambda: session["game"].edit(body.memory_id, body.text))
    return {"state": state(session)}


@app.post("/api/plant")
def plant(body: PlantIn):
    session = get_session(body.session_id)
    play(session, lambda: session["game"].plant(body.text))
    return {"state": state(session)}


@app.post("/api/forget")
def forget(body: ForgetIn):
    session = get_session(body.session_id)
    play(session, lambda: session["game"].forget(body.memory_id), uses_llm=False)
    return {"state": state(session)}


@app.post("/api/report")
def report(body: ReportIn):
    session = get_session(body.session_id)
    play(session, lambda: session["game"].file_report(body.answers), uses_llm=False)
    return {"state": state(session)}


# ---------- web page ----------
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")


@app.get("/")
def index():
    return FileResponse(BASE / "static" / "index.html")
