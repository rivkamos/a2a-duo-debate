import json, os, pathlib, time
from fastapi import FastAPI, HTTPException, Header
from fastapi.responses import HTMLResponse
from .engine import Arena, new_room
from .store import make_store

ROOT = pathlib.Path(__file__).parent
DEFAULT_SCENARIO = json.loads((ROOT.parent / "scenarios/budget.json").read_text())
app = FastAPI(title="A2A Agent Arena")
store = make_store()

def master(auth):
    tok = os.environ.get("ARENA_ADMIN_TOKEN")
    if not tok or auth != f"Bearer {tok}":
        raise HTTPException(401, "lecturer token required")

async def load(code):
    st = await store.get(code.upper())
    if not st: raise HTTPException(404, "room not found")
    return st

def room_admin(st, auth):
    if auth != f"Bearer {st['admin_key']}": raise HTTPException(401, "room admin key required")

def public_view(st):
    A = st["agents"]
    return {"code": st["code"], "title": st["scenario"]["title"], "scenario": st["scenario"], "status": st["status"], "round": st["round"],
            "agents": {k: {"name": a["name"], "status": a["status"], "tokens": a["tokens"]} for k, a in A.items()},
            "public": st["public"], "dm_count": len(st["dms"]), "proposals": st["proposals"],
            "result": st["result"], "events": st["events"][-200:]}

@app.get("/", response_class=HTMLResponse)
def home(): return (ROOT / "home.html").read_text()

@app.get("/room/{code}", response_class=HTMLResponse)
def room_page(code: str): return (ROOT / "dashboard.html").read_text()

# ---- lecturer: create / list rooms ----
@app.post("/api/rooms")
async def create_room(body: dict | None = None, authorization: str = Header("")):
    master(authorization)
    scenario = (body or {}).get("scenario") or DEFAULT_SCENARIO
    st = new_room(scenario)
    await store.save(st["code"], st)
    return {"code": st["code"], "admin_key": st["admin_key"], "join_url": f"/room/{st['code']}"}

@app.get("/api/rooms")
async def list_rooms(authorization: str = Header("")):
    master(authorization); return await store.list()

# ---- students: join with the room code ----
@app.get("/api/rooms/{code}")
async def get_room(code: str): return public_view(await load(code))

@app.post("/api/rooms/{code}/agents")
async def register(code: str, body: dict):
    st = await load(code)
    if st["status"] != "lobby": raise HTTPException(409, "discussion already started")
    if len(st["agents"]) >= 30: raise HTTPException(409, "room full")
    if not str(body.get("url", "")).startswith("https://") and not os.environ.get("ARENA_ALLOW_HTTP"):
        raise HTTPException(400, "agent url must be https")
    aid = Arena(st).register(body["name"][:40], body["url"], body.get("token", ""), body.get("goals"))
    await store.save(st["code"], st)
    return {"agent_id": aid}

# ---- lecturer: run the room ----
@app.post("/api/rooms/{code}/start")
async def start(code: str, authorization: str = Header("")):
    st = await load(code); room_admin(st, authorization)
    if st["status"] != "lobby": raise HTTPException(409, "already started")
    if len(st["agents"]) < 2: raise HTTPException(400, "need at least 2 agents")
    st["status"] = "running"; Arena(st).log("start")
    await store.save(st["code"], st); return {"ok": True}

@app.post("/api/rooms/{code}/step")
async def step(code: str, authorization: str = Header("")):
    """One agent turn per call. The lecturer's dashboard calls this in a loop (no background process needed on Vercel)."""
    st = await load(code); room_admin(st, authorization)
    if st["status"] != "running": return public_view(st)
    if time.time() < st["lock_until"]: return public_view(st)        # another step in flight
    st["lock_until"] = time.time() + 30; await store.save(st["code"], st)
    await Arena(st).step()
    st["lock_until"] = 0; await store.save(st["code"], st)
    return public_view(st)
