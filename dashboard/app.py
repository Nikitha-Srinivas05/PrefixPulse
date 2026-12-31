import asyncio, uuid
from pathlib import Path
from typing import Literal
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from simulator import attack_run, multi
from .engine import Sim

app = FastAPI()
S = dict(sim=Sim(), run=uuid.uuid4().hex, seq=0, playing=False, speed=1.0)
clients = set()

class Control(BaseModel):
    action: Literal["start", "pause", "step", "reset", "speed", "replay", "tamper", "outage"]
    n: int = Field(3, ge=1, le=8)
    policy: Literal["own_turn", "round_robin", "priority"] = "priority"
    budget: int = Field(100, ge=40, le=1000)
    seed: int = Field(0, ge=0)
    speed: float = Field(1, ge=0.25, le=8)
    device: int = 1

def message(events=()):
    return dict(run=S["run"], seq=S["seq"], playing=S["playing"], events=list(events), state=S["sim"].snapshot())

def delta(old, new):
    """Only what changed since the last published state."""
    out = {k: v for k, v in new.items() if k not in ("devices", "windows") and v != old[k]}
    top = old["windows"][-1]["index"] if old["windows"] else -1
    out["windows"] = [w for w in new["windows"] if w["index"] > top]
    out["devices"] = [{"id": b["id"], **{k: v for k, v in b.items() if v != a[k]}}
                      for a, b in zip(old["devices"], new["devices"])]
    return out

async def publish(events=()):
    S["seq"] += 1
    m = message([{k: e.get(k) for k in ("id", "device", "cls", "status", "turn")} for e in events])
    last, S["last"] = S.get("last"), (S["run"], m["state"])
    if last and last[0] == S["run"]:
        m["delta"] = delta(last[1], m.pop("state"))
    for ws in list(clients):
        try: await ws.send_json(m)
        except Exception: clients.discard(ws)

async def player():
    while S["playing"]:
        events = S["sim"].step()
        S["playing"] = not S["sim"].done
        await publish(events)
        await asyncio.sleep(1.5 / S["speed"])

@app.post("/api/control")
async def control(c: Control):
    a, events = c.action, []
    if a == "start" and not S["playing"] and not S["sim"].done:
        S["playing"] = True
        S["task"] = asyncio.create_task(player())
    elif a in ("pause", "step", "reset"):
        S["playing"] = False
        if "task" in S: S["task"].cancel()
        if a == "step": events = S["sim"].step()
        if a == "reset": S.update(sim=Sim(c.n, c.policy, c.budget, c.seed), run=uuid.uuid4().hex, seq=0)
    elif a == "outage": S["sim"].outage = 5
    elif a == "speed": S["speed"] = c.speed
    elif a in ("replay", "tamper"): S["sim"].attack(c.device, a)
    await publish(events)
    return message()

@app.get("/api/snapshot")
def snapshot(): return message()

@app.get("/api/experiments")
def experiments(budget: int = 100, seeds: int = 3):
    seeds, budget = max(1, min(seeds, 50)), max(40, min(budget, 1000))
    return [multi.run(p, n, budget, seeds, detail=True) for n in (1, 3, 5) for p in multi.POLICIES]

@app.get("/api/history")
def history(): return S["sim"].log

@app.get("/api/lifecycle/{frame}")
def lifecycle(frame: str): return S["sim"].lifecycle(frame)

@app.get("/api/device/{device}")
def device_timeline(device: int): return S["sim"].timeline(device)

@app.get("/api/prefix/{device}")
def prefix(device: int): return S["sim"].prefix(device) if device in S["sim"].ids else []

@app.get("/api/attacks")
def attacks():
    clean, bad = attack_run.run(False), attack_run.run(True)
    return dict(tried=bad["tried"], blocked=bad["blocked"], identical=clean["final"] == bad["final"])

@app.websocket("/ws")
async def socket(ws: WebSocket):
    await ws.accept()
    clients.add(ws)
    try:
        await ws.send_json(message())
        while True: await ws.receive_text()
    except WebSocketDisconnect: clients.discard(ws)

@app.get("/")
def index(): return FileResponse(DIST / "index.html")

DIST = Path(__file__).parent / "web" / "dist"
app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")
