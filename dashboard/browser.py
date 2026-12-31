"""The routes of app.py without a server, for the GitHub Pages build (runs in Pyodide)."""
import json
import uuid
from urllib.parse import parse_qs, urlparse

from simulator import attack_run, multi
from .engine import Sim

S = dict(sim=Sim(), run=uuid.uuid4().hex, seq=0, playing=False, speed=1.0)


def message(events=()):
    return dict(run=S["run"], seq=S["seq"], playing=S["playing"], events=list(events), state=S["sim"].snapshot())


def publish(events=()):
    S["seq"] += 1
    keys = ("id", "device", "cls", "status", "turn")
    return json.dumps(message([{k: e.get(k) for k in keys} for e in events]))


def tick():
    events = S["sim"].step()
    S["playing"] = not S["sim"].done
    return publish(events)


def control(body):
    c = dict(n=3, policy="priority", budget=100, seed=0, speed=1, device=1)
    c.update(json.loads(body))
    if not (1 <= c["n"] <= 8 and 40 <= c["budget"] <= 1000 and c["seed"] >= 0 and 0.25 <= c["speed"] <= 8):
        return None
    a, events = c["action"], []
    if a == "start" and not S["sim"].done:
        S["playing"] = True
    elif a in ("pause", "step", "reset"):
        S["playing"] = False
        if a == "step":
            events = S["sim"].step()
        if a == "reset":
            S.update(sim=Sim(c["n"], c["policy"], c["budget"], c["seed"]), run=uuid.uuid4().hex, seq=0)
    elif a == "outage":
        S["sim"].outage = 5
    elif a == "speed":
        S["speed"] = c["speed"]
    elif a in ("replay", "tamper"):
        S["sim"].attack(c["device"], a)
    return publish(events)


def get(url):
    u = urlparse(url)
    q = {k: int(v[0]) for k, v in parse_qs(u.query).items()}
    _, _, name, *rest = u.path.split("/")
    sim = S["sim"]
    if name == "snapshot":
        out = message()
    elif name == "experiments":
        seeds, budget = max(1, min(q.get("seeds", 3), 50)), max(40, min(q.get("budget", 100), 1000))
        out = [multi.run(p, n, budget, seeds, detail=True) for n in (1, 3, 5) for p in multi.POLICIES]
    elif name == "history":
        out = sim.log
    elif name == "lifecycle":
        out = sim.lifecycle(rest[0])
    elif name == "device":
        out = sim.timeline(int(rest[0]))
    elif name == "prefix":
        out = sim.prefix(int(rest[0])) if int(rest[0]) in sim.ids else []
    elif name == "attacks":
        clean, bad = attack_run.run(False), attack_run.run(True)
        out = dict(tried=bad["tried"], blocked=bad["blocked"], identical=clean["final"] == bad["final"])
    else:
        raise ValueError(url)
    return json.dumps(out)
