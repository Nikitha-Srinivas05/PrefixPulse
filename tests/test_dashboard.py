import pytest
from fastapi.testclient import TestClient
from dashboard.app import app
from dashboard.engine import Sim
from simulator import multi

@pytest.mark.parametrize("policy", multi.POLICIES)
def test_stepping_matches_batch_experiment(policy):
    s = Sim(3, policy)
    while not s.done:
        s.step()
        w = s.history[-1]
        assert w["frames"] <= w["capacity"]
    got = round(multi.jain([len(v.points) for v in s.gw.servers.values()]), 3)
    assert got == multi.run(policy, 3, 100, 1)["fairness"]

def test_controls_events_and_replay():
    with TestClient(app) as c, c.websocket_connect("/ws") as ws:
        ws.receive_json()
        c.post("/api/control", json={"action": "reset", "n": 5})
        assert len(ws.receive_json()["state"]["devices"]) == 5
        for _ in range(40):
            c.post("/api/control", json={"action": "step"})
            m = ws.receive_json()
            got = [e["device"] for e in m["events"] if e["status"] in ("acked", "received")]
            if got: break
        d = got[0]
        c.post("/api/control", json={"action": "replay", "device": d})
        assert ws.receive_json()["delta"]["security"][-1]["reason"] == "replay"

def test_history_prefix_and_attacks():
    with TestClient(app) as c:
        c.post("/api/control", json={"action": "reset"})
        for _ in range(60):
            c.post("/api/control", json={"action": "step"})
        assert all(i["reason"] for i in c.get("/api/history").json())
        assert c.get("/api/prefix/1").status_code == 200
        r = c.get("/api/attacks").json()
        assert r["identical"] and r["tried"] == r["blocked"]


def test_lifecycle_matches_latest_status():
    from dashboard.engine import Sim
    sim = Sim(3, "priority", 100, 0)
    for _ in range(40):
        for item in sim.step():
            steps = sim.lifecycle(item["id"])
            assert steps and steps[-1]["state"] == item["status"]
    assert sim.lifecycle("nope") == []


def test_outage_recovers_and_overhead():
    from dashboard.engine import Sim
    from simulator import multi
    sim = Sim(3, "priority", 100, 0)
    sim.outage = 5
    for _ in range(5):
        assert all(i["status"] in ("lost", "deferred") for i in sim.step())
    for _ in range(40):
        sim.step()
    snap = sim.snapshot()
    assert sum(d["acked"] for d in snap["devices"]) > 0 and sum(d["retries"] for d in snap["devices"]) > 0
    assert snap["security_bytes"] == 12 * sum(d["sent"] for d in snap["devices"])
    assert len(multi.run("priority", 3, 100, 1, detail=True)["per_sensor"]) == 3
    assert "per_sensor" not in multi.run("priority", 1, 100, 1)


def test_delta_rebuilds_full_state_and_is_smaller():
    import json
    from dashboard.app import delta
    from dashboard.engine import Sim
    sim = Sim(5)
    old = sim.snapshot()
    full = small = 0
    for _ in range(80):
        sim.step()
        new, d = sim.snapshot(), None
        d = delta(old, new)
        rebuilt = {**old, **d, "windows": (old["windows"] + d["windows"])[-60:],
                   "devices": [{**a, **b} for a, b in zip(old["devices"], d["devices"])]}
        assert rebuilt == new
        full, small, old = full + len(json.dumps(new)), small + len(json.dumps(d)), new
    assert small < full
    print("DELTA", round(100 * small / full))
    assert sim.timeline(1)
