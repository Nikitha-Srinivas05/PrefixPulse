"""Eight controlled end-to-end scenarios: expected behaviour against observed behaviour.
    python -m evaluation.scenarios      # writes scenarios.csv and two traces"""
import csv
import dataclasses

from common import Reading
from config import DEFAULT
from sensor.node import AdaptiveStrategy
from server.server import Stage
from simulator.channel import Window
from simulator.run_experiments import simulate
from evaluation.common_metrics import frame_class
from evaluation.trace import OUT, Recorder

CLEAN = dataclasses.replace(DEFAULT, packet_loss=0.0, ack_loss=0.0)
HOUR = 3600


def levels(*parts):
    """One reading per minute from a list of level lists."""
    flat = [v for p in parts for v in p]
    return [Reading(i * 60, v) for i, v in enumerate(flat)]


def calm(minutes, base=2.0):
    return [base + 0.02 * (i % 3) for i in range(minutes)]


def flood(peak=4.3, rise=20, hold=15, fall=20):
    ripple = [0, 0.02, 0.15, 0.02, 0, -0.06, 0, 0.05]
    up = [2.0 + (peak - 2.0) * (i + 1) / rise + ripple[i % 8] for i in range(rise)]
    down = [peak - (peak - 2.0) * (i + 1) / fall for i in range(fall)]
    return up + [peak + ripple[i % 8] for i in range(hold)] + down


def windows(times_and_bytes):
    return [Window(i, 0, t, 5.0, cap) for i, (t, cap) in enumerate(times_and_bytes)]


def every(start_s, stop_s, step_s, capacity):
    return [(t, capacity) for t in range(start_s, stop_s, step_s)]


def play(readings, contacts, cfg=CLEAN):
    """Run the real system; return (node, server, account, trace recorder, peak sizes)."""
    rec, peak = Recorder(), dict(events=0, readings=0, states=0, queue=0, violations=0)

    def tap(kind, t, node, server, **d):
        rec(kind, t, node=node, server=server, **d)
        peak["events"] = max(peak["events"], len(node.events))
        peak["readings"] = max(peak["readings"], sum(len(v[1]) for v in node.events.values()))
        peak["states"] = max(peak["states"], len(node.resume.states))
        if kind == "contact":
            peak["queue"] = max(peak["queue"], len(d["frames"]))
            classes = [c for c in map(frame_class, d["frames"]) if c is not None]
            peak["violations"] += classes != sorted(classes)

    node, server, account = simulate(AdaptiveStrategy, readings, windows(contacts), cfg, tap=tap)
    return node, server, account, rec, peak


def stages(server):
    return {e: server.view(e).stage for e in server.alerts}


def all_complete(server):
    return bool(server.alerts) and all(s == Stage.COMPLETE for s in stages(server).values())


def first(rec, kind, **match):
    return next((r for r in rec.records if r["type"] == kind
                 and all(r.get(k) == v for k, v in match.items())), None)


def normal():
    data = levels(calm(30), flood(), calm(60))
    end = data[-1].t_s
    node, server, _, rec, _ = play(data, every(600, end + 1, 600, 500))
    kinds = [r["stage"] for r in rec.records if r["type"] == "event_detected"]
    seen = [r["stage"] for r in rec.records if r["type"] == "gateway_reconstruction"]
    ok = kinds[:2] == ["EARLY_WATCH", "CONFIRMED"] and all_complete(server)
    return ok, f"detector {kinds}; final {[s.name for s in stages(server).values()]}; " \
               f"{len(seen)} gateway updates", rec


def severe():
    data = levels(calm(30), flood(), calm(60))
    node, server, account, rec, peak = play(data, every(2400, 8 * HOUR, 600, 40))
    tx = [r for r in rec.records if r["type"] == "packet_transmission"]
    ok = tx[0]["packet"] == "ALERT" and peak["violations"] == 0 and all(
        s >= Stage.ALERT_ONLY for s in stages(server).values())
    return ok, f"40 B windows; first frame {tx[0]['packet']}; priority violations " \
               f"{peak['violations']}; final {[s.name for s in stages(server).values()]}", rec


def repeated():
    data = levels(calm(30), flood(), calm(240))
    cfg = dataclasses.replace(DEFAULT, packet_loss=0.2, ack_loss=0.5)
    node, server, account, rec, _ = play(data, every(2400, data[-1].t_s, 600, 60), cfg)
    cuts = sum(r["type"] == "channel_interruption" for r in rec.records)
    lost = sum(r["type"] == "ack_lost" for r in rec.records)
    ok = cuts > 0 and lost > 0 and all_complete(server) and len(server.alerts) == 1
    return ok, f"{cuts} cut-offs, {lost} lost ACKs, {server.duplicates} duplicates suppressed, " \
               f"{len(server.alerts)} event(s) at gateway, complete={all_complete(server)}", rec


def congestion():
    # a minor flood the gateway never hears about, then a critical one; windows only after
    data = levels(calm(30), flood(3.3), calm(60), flood(4.4), calm(5))
    end = data[-1].t_s
    node, server, _, rec, _ = play(data, [(end, 60), (end + 600, 60)])
    tx = [r for r in rec.records if r["type"] == "packet_transmission"]
    critical = max(server.alerts, key=lambda e: server.alerts[e][0].severity)
    ok = tx[0]["packet"] == "ALERT" and tx[0]["event"] == critical \
        and server.alerts[critical][0].severity == 1.0
    return ok, f"first frame: {tx[0]['packet']} of event {tx[0]['event']} " \
               f"(critical event is {critical})", rec


def sequential():
    data = levels(calm(30), *[flood(3.5 + 0.1 * k) + calm(90) for k in range(10)])
    node, server, _, rec, peak = play(data, every(600, data[-1].t_s + 3 * HOUR, 900, 500))
    ok = len(server.alerts) == 10 and all_complete(server)
    return ok, f"10 floods: {len(server.alerts)} alerts, " \
               f"{sum(s == Stage.COMPLETE for s in stages(server).values())} complete, " \
               f"peak stored events {peak['events']}", rec


def partial():
    data = levels(calm(30), flood())
    node, server, _, rec, _ = play(data, [(data[-1].t_s, 60)])
    v = server.view(1)
    ok = v.alert is not None and v.coarse_complete and v.stage != Stage.COMPLETE \
        and "refinements_pending" in v.missing
    return ok, f"stage {v.stage.name}, {len(v.curve)} points, missing {list(v.missing)}", rec


def recovery():
    data = levels(calm(30), flood(), calm(60))
    node, server, _, rec, _ = play(data, [(data[60].t_s, 60), (data[-1].t_s + 72 * HOUR, 1000)])
    before = [r for r in rec.records if r["type"] == "gateway_reconstruction"]
    kept = dict(before[0]["points"])
    now = dict(server.view(1).curve)
    ok = all(now.get(t) == y for t, y in kept.items()) and all_complete(server)
    return ok, f"after a 72 h outage: {[s.name for s in stages(server).values()]}; " \
               f"{len(kept)} early points unchanged; duplicates {server.duplicates}", rec


def long_run():
    """30 days, 120 floods (plus calm), lossy channel."""
    data = levels(calm(30), *[flood(3.3 + 0.1 * (k % 12)) + calm(305) for k in range(120)])
    contacts = every(600, data[-1].t_s + 6 * HOUR, HOUR, 150)
    node, server, account, rec, peak = play(data, contacts, DEFAULT)
    complete = sum(s == Stage.COMPLETE for s in stages(server).values())
    accounting = account.sent_bytes == (account.alert_bytes + account.status_bytes
                                        + account.curve_bytes + account.background_bytes)
    ok = (len(server.alerts) == 120 and peak["events"] <= DEFAULT.e_max + 1
          and peak["readings"] <= DEFAULT.buffer_capacity and peak["states"] < 2000
          and accounting and peak["violations"] == 0)
    days = data[-1].t_s / 86400
    return ok, f"{days:.0f} days: {len(server.alerts)}/120 alerts, {complete} complete; peaks: " \
               f"{peak['events']} events, {peak['readings']} readings, {peak['states']} sender " \
               f"states, {peak['queue']} queued frames; {server.duplicates} duplicates; " \
               f"byte accounting consistent={accounting}", rec


SCENARIOS = [
    ("1 normal", "EARLY WATCH then CONFIRMED; gateway reaches COMPLETE", normal),
    ("2 severe bandwidth (40 B)", "alert goes first; priority order held; useful partial state", severe),
    ("3 repeated interruption", "resume with losses; no duplicate events; completes", repeated),
    ("4 critical during congestion", "critical alert is the first frame", congestion),
    ("5 multiple events", "10 events, more than the 8-event store; all delivered", sequential),
    ("6 partial reconstruction", "alert + L1 usable, refinements reported missing", partial),
    ("7 recovery after 72 h", "earlier points unchanged; completes", recovery),
    ("8 long running", "bounded events, readings, sender state; all alerts delivered", long_run),
]


def main():
    rows = []
    for name, expected, fn in SCENARIOS:
        ok, observed, rec = fn()
        rows.append({"scenario": name, "expected": expected, "observed": observed,
                     "result": "PASS" if ok else "FAIL"})
        print(rows[-1]["result"], name, "|", observed)
        if name[0] in "37":
            rec.write(f"{OUT}/trace_scenario{name[0]}.jsonl")
    with open(f"{OUT}/scenarios.csv", "w", newline="") as f:
        out = csv.DictWriter(f, fieldnames=list(rows[0]))
        out.writeheader()
        out.writerows(rows)


if __name__ == "__main__":
    main()
