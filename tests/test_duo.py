import asyncio
from orchestrator.engine import Arena, new_room
import json, pathlib
from fastapi.testclient import TestClient
from duo.debater import build_debater
from duo.personas import TECH, EDU


def test_agent_cards_differ():
    cards = [TestClient(build_debater(p)).get("/.well-known/agent-card.json").json() for p in (TECH, EDU)]
    assert cards[0]["name"] != cards[1]["name"] and cards[0]["skills"] != cards[1]["skills"]


def test_red_lines_enforced_by_guard():
    c = TestClient(build_debater(EDU, token="t"))
    view = {"scenario": {"categories": ["labs", "scholarships", "library", "enrichment", "infrastructure"], "total_budget": 1000000},
            "you": "a2", "round": 1, "public_messages": [],
            "proposals": {"p1": {"by": "a1", "votes": {}, "allocation": {"labs": 900000, "scholarships": 0, "library": 0, "enrichment": 0, "infrastructure": 100000}}}}
    body = {"params": {"message": {"parts": [{"kind": "data", "data": {"view": view}}]}}}
    acts = c.post("/a2a", json=body, headers={"Authorization": "Bearer t"}).json()["result"]["parts"][0]["data"]["actions"]
    assert [a for a in acts if a["type"] == "vote"][0]["approve"] is False
