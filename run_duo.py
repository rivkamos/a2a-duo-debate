"""Run a two-agent discussion through the arena orchestrator (same flow as scripts/demo.py)."""
import json, os, threading, time
import httpx, uvicorn

os.environ.update(ARENA_ADMIN_TOKEN="admin", ARENA_ALLOW_HTTP="1")
from orchestrator.app import app as orch
from duo.debater import build_debater
from duo.personas import TECH, EDU


def serve(app, port):
    threading.Thread(target=uvicorn.Server(uvicorn.Config(app, port=port, log_level="error")).run, daemon=True).start()


def main():
    serve(orch, 8000)
    for i, p in enumerate((TECH, EDU)):
        serve(build_debater(p, token=f"t{i}"), 9001 + i)
    time.sleep(1.5)
    B = "http://localhost:8000"
    room = httpx.post(f"{B}/api/rooms", headers={"Authorization": "Bearer admin"}).json()
    code, H = room["code"], {"Authorization": f"Bearer {room['admin_key']}"}
    for i, p in enumerate((TECH, EDU)):
        card = httpx.get(f"http://localhost:{9001+i}/.well-known/agent-card.json").json()   # discovery
        print(f"נמצא סוכן: {card['name']}  [{card['skills'][0]['name']}]")
        httpx.post(f"{B}/api/rooms/{code}/agents", json={"name": p["name"], "url": f"http://localhost:{9001+i}",
                   "token": f"t{i}", "goals": p["config"]})
    httpx.post(f"{B}/api/rooms/{code}/start", headers=H)
    seen = 0
    while True:
        s = httpx.post(f"{B}/api/rooms/{code}/step", headers=H, timeout=60).json()
        for m in s["public"][seen:]:
            print(f"\n[סבב {s['round']}] {s['agents'][m['from']]['name']}:\n  {m['text']}")
        seen = len(s["public"])
        if s["status"] == "finished":
            break
    print("\n=== אירועים ==="); [print(e) for e in s["events"] if e["kind"] in ("rejected","agent_error","propose","vote")]
    print("\n=== תוצאה ===")
    print(json.dumps(s["result"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
