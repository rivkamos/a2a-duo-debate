"""Room storage: in-memory for local dev, Supabase (PostgREST) for production."""
import os, time
import httpx

class MemoryStore:
    def __init__(self): self.rooms = {}
    async def get(self, code): return self.rooms.get(code)
    async def save(self, code, state): self.rooms[code] = state
    async def list(self): return [{"code": c, "title": s["scenario"]["title"], "status": s["status"], "agents": len(s["agents"])} for c, s in self.rooms.items()]

class SupabaseStore:
    def __init__(self, url, key):
        self.base = url.rstrip("/") + "/rest/v1/rooms"
        self.h = {"apikey": key, "Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    async def get(self, code):
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.get(self.base, params={"code": f"eq.{code}", "select": "state"}, headers=self.h)
            r.raise_for_status(); rows = r.json()
            return rows[0]["state"] if rows else None
    async def save(self, code, state):
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.post(self.base, headers={**self.h, "Prefer": "resolution=merge-duplicates"},
                             json={"code": code, "state": state, "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
            r.raise_for_status()
    async def list(self):
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.get(self.base, params={"select": "code,state", "order": "updated_at.desc"}, headers=self.h)
            r.raise_for_status()
            return [{"code": x["code"], "title": x["state"]["scenario"]["title"], "status": x["state"]["status"], "agents": len(x["state"]["agents"])} for x in r.json()]

def make_store():
    if os.environ.get("SUPABASE_URL") and os.environ.get("SUPABASE_SERVICE_KEY"):
        return SupabaseStore(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_KEY"])
    return MemoryStore()
