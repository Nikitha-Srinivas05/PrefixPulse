"""Timestamped, replayable event records taken from a real run (nothing is made up here).
One JSON object per line: {"n": order, "t_s": sim time, "type": ..., ...}
    python -m evaluation.trace [--seed 3] [--budget 60]"""
import argparse
import json

import protocol
from common import PacketType
from config import DEFAULT
from sensor.node import AdaptiveStrategy
from simulator.channel import generate_windows
from simulator.generator import HORIZON_S, generate_scenario
from simulator.run_experiments import simulate

OUT = "results/evaluation"


def describe(frame):
    p = protocol.decode(frame)
    d = {"packet": p.type.name, "event": p.event_id, "seq": p.seq, "bytes": len(frame)}
    if p.type == PacketType.CURVE:
        d["layer"] = p.layer >> 4
    return d


class Recorder:
    """Pass as simulate(tap=recorder). Reads state; changes nothing."""

    def __init__(self):
        self.records, self.views = [], {}
        self.watches = self.confirms = 0
        self.statuses = {}

    def add(self, kind, t_s, **data):
        self.records.append({"n": len(self.records), "t_s": t_s, "type": kind, **data})

    def __call__(self, kind, t_s, node, server, **d):
        if kind == "reading":
            r = d["reading"]
            self.add("sensor_reading", t_s, level_m=round(r.level_m, 3))
            det = node.detector
            for t, ev in det.watch_log[self.watches:]:
                self.add("event_detected", t, event=ev, stage="EARLY_WATCH")
            for t, ev in det.confirm_log[self.confirms:]:
                self.add("event_detected", t, event=ev, stage="CONFIRMED")
            self.watches, self.confirms = len(det.watch_log), len(det.confirm_log)
            for ev_id, (ev, _) in node.events.items():
                if self.statuses.get(ev_id) != ev.status.name:
                    self.statuses[ev_id] = ev.status.name
                    self.add("event_state", t_s, event=ev_id, status=ev.status.name,
                             severity=ev.severity)
            return
        frames, window = d["frames"], d["window"]
        queue = [describe(f) for f in frames]
        for q in queue:
            if q["packet"] == "ALERT":
                self.add("alert_created", t_s, event=q["event"])
        self.add("queue_update", t_s, frames=len(queue), bytes=sum(q["bytes"] for q in queue))
        self.add("scheduling_decision", t_s, order=queue)
        for i, q in enumerate(queue):
            if i in d["sent"]:
                outcome = ("refused_missing_parent" if i in d["deferred"]
                           else "delivered" if i in d["arrived"] else "lost")
                self.add("packet_transmission", t_s, outcome=outcome, **q)
        if len(d["sent"]) < len(frames):
            self.add("channel_interruption", t_s, window=window.index,
                     not_sent=len(frames) - len(d["sent"]))
        if d["ack"]:
            if d["acked"]:
                self.add("ack_received", t_s, seqs=d["acked"], bytes=len(d["ack"]))
            else:
                self.add("ack_lost", t_s, bytes=len(d["ack"]))
        for ev_id in sorted(server.event_points.keys() | server.alerts.keys()):
            v = server.view(ev_id)
            state = (v.stage.name, len(v.curve))
            if self.views.get(ev_id) != state:
                self.views[ev_id] = state
                self.add("gateway_reconstruction", t_s, event=ev_id, stage=v.stage.name,
                         points=[[t, y] for t, y in v.curve], missing=list(v.missing))
                if v.stage.name == "COMPLETE":
                    self.add("refinement_complete", t_s, event=ev_id, bound_m=v.bound_m)

    def write(self, path):
        with open(path, "w") as f:
            for r in self.records:
                f.write(json.dumps(r) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=3)
    ap.add_argument("--budget", type=int, default=60)
    args = ap.parse_args()
    readings, _ = generate_scenario(args.seed)
    windows = list(generate_windows(args.seed, HORIZON_S, args.budget))
    rec = Recorder()
    simulate(AdaptiveStrategy, readings, windows, DEFAULT, tap=rec)
    path = f"{OUT}/trace_seed{args.seed}_{args.budget}B.jsonl"
    rec.write(path)
    print(path, len(rec.records), "records")


if __name__ == "__main__":
    main()
