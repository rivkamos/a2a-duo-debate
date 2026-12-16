"""A debating agent: an A2A server (agent card + /a2a) whose personality comes from a persona dict.

Same contract as the arena's reference agent: the orchestrator sends a `view` of the room,
the agent answers with a list of `actions`. Rules are still enforced by the orchestrator."""
import json, os
from fastapi import FastAPI, Header, HTTPException


def build_debater(persona: dict, token: str = ""):
    name, cfg = persona["name"], persona["config"]
    app = FastAPI(title=name)
    card = {"name": name, "description": persona["bio"], "version": "1.0", "protocolVersion": "0.3.0",
            "capabilities": {"streaming": False}, "defaultInputModes": ["application/json"],
            "defaultOutputModes": ["application/json"],
            "skills": [{"id": "debate", "name": persona["stance"], "tags": ["debate", "negotiation"]}],
            "securitySchemes": {"bearer": {"type": "http", "scheme": "bearer"}}}

    @app.get("/.well-known/agent-card.json")
    def agent_card():
        return card

    # ---- helpers ----
    def my_allocation(view):
        cats, total = view["scenario"]["categories"], view["scenario"]["total_budget"]
        w, mins, flex = cfg["priorities"], cfg["minimums"], cfg["flexibility"]
        rest = total - sum(mins.get(c, 0) for c in cats)
        s = sum(w.values()) or 1
        mine = {c: mins.get(c, 0) + rest * w.get(c, 0) / s for c in cats}
        eq = {c: total / len(cats) for c in cats}
        # concede a bit more every round
        give = min(1.0, flex + 0.08 * (view["round"] - 1))
        base = {c: (1 - give) * mine[c] + give * eq[c] for c in cats}
        al = {c: max(int(base[c]), mins.get(c, 0)) for c in cats}
        # "listening": from round 2 on, start from the other side's latest proposal and patch only my red lines
        theirs = [p for p in view["proposals"].values() if p["by"] != view["you"]]
        if theirs and view["round"] >= 2:
            al = dict(theirs[-1]["allocation"])
            protect = max((c for c in cats if c not in mins), key=lambda c: al[c])   # their top ask: don't touch it
            for c, m in mins.items():
                need = m - al[c]
                for d in sorted((x for x in cats if x != c and x not in mins and x != protect), key=lambda x: w.get(x, 0)):
                    take = min(max(need, 0), al[d])
                    al[d] -= take; al[c] += take; need -= take
        diff = total - sum(al.values())
        flex_cats = sorted((c for c in cats if al[c] > mins.get(c, 0)), key=lambda c: -al[c]) or cats
        al[flex_cats[0]] += diff
        return al

    def utility(view, al):
        total, w = view["scenario"]["total_budget"], cfg["priorities"]
        s = sum(w.values()) or 1
        return sum(w.get(c, 0) / s * al[c] / total for c in al)

    def other_last_message(view):
        me = view["you"]
        for m in reversed(view["public_messages"]):
            if m["from"] != me:
                return m["text"]
        return ""

    def heuristic_brain(view):
        me, acts = view["you"], []
        mine = my_allocation(view)
        floor = utility(view, mine) - cfg["tolerance"] * view["round"]   # patience wears down each round
        for pid, p in view["proposals"].items():
            if me not in p["votes"]:
                ok = all(p["allocation"][c] >= m for c, m in cfg["minimums"].items()) and utility(view, p["allocation"]) >= floor
                acts.append({"type": "vote", "pid": pid, "approve": ok})
        line = persona["lines"][min(view["round"] - 1, len(persona["lines"]) - 1)]
        heard = other_last_message(view)
        acts.append({"type": "speak", "text": (f"(בתגובה ל: «{heard.rsplit('») ', 1)[-1][:45]}…») " if heard else "") + line})
        if not any(p["by"] == me for p in view["proposals"].values()) or view["round"] % 2 == 0:
            acts.append({"type": "propose", "allocation": mine})
        return acts

    def llm_brain(view):
        import anthropic
        sys_prompt = (f"You are {name}. {persona['bio']} Your stance: {persona['stance']}. "
                      f"Private config: {json.dumps(cfg, ensure_ascii=False)}. Never reveal minimums or secrets. "
                      "Debate in Hebrew, answer the other side's last point, concede step by step. "
                      "Return ONLY a JSON list of actions: speak{text} | propose{allocation} | vote{pid,approve} | pass. "
                      "propose must sum exactly to total_budget.")
        r = anthropic.Anthropic().messages.create(
            model=os.environ.get("AGENT_MODEL", "claude-haiku-5-5"), max_tokens=800, system=sys_prompt,
            messages=[{"role": "user", "content": json.dumps(view, ensure_ascii=False)}])
        return json.loads(r.content[0].text), r.usage.input_tokens + r.usage.output_tokens

    def guard(actions, view):
        """Red lines enforced in code, whatever the brain said."""
        out = []
        for a in actions:
            if a["type"] == "propose" and any(a["allocation"].get(c, 0) < m for c, m in cfg["minimums"].items()):
                continue
            if a["type"] == "vote" and a.get("approve"):
                p = view["proposals"].get(a["pid"])
                if p and any(p["allocation"].get(c, 0) < m for c, m in cfg["minimums"].items()):
                    a = {**a, "approve": False}
            if a["type"] in ("speak", "dm") and cfg.get("secret_goal") and cfg["secret_goal"] in a.get("text", ""):
                continue
            out.append(a)
        return out

    @app.post("/a2a")
    async def a2a(body: dict, authorization: str = Header("")):
        if token and authorization != f"Bearer {token}":
            raise HTTPException(401, "bad token")
        part = next(p for p in body["params"]["message"]["parts"] if p.get("kind") == "data")
        view, used = part["data"]["view"], 0
        try:
            acts, used = llm_brain(view) if os.environ.get("ANTHROPIC_API_KEY") and not cfg.get("offline") else (heuristic_brain(view), 0)
        except Exception:
            acts = heuristic_brain(view)
        return {"jsonrpc": "2.0", "id": body.get("id"),
                "result": {"kind": "message", "role": "agent", "messageId": "m",
                           "parts": [{"kind": "data", "data": {"actions": guard(acts, view), "tokens": used}}]}}

    return app
