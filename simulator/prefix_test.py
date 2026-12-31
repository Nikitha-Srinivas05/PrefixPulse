"""Prefix-failure matrix and all-cut-points test:  python -m simulator.prefix_test [--seeds 200]"""
import argparse
import copy
import csv
import dataclasses
import os
from statistics import mean, median

import protocol
from common import PacketType, Reading
from config import DEFAULT
from sensor.node import AdaptiveStrategy, OurStrategy
from server.server import Server, Stage
from simulator.channel import Window, transmit
from simulator.generator import generate_scenario
from simulator.retention_metrics import curve_rmse

OUT = "results/retention"
CFG = dataclasses.replace(DEFAULT, packet_loss=0.0, ack_loss=0.0)   # isolate the cut-off


def storm():
    """A rise with ripples of three sizes, so that L1, L2 and L3 all exist."""
    ripple = [0, 0.02, 0.2, 0.02, 0, -0.06, 0, 0.05]
    levels = [2.0] * 10 + [2.0 + 0.08 * i + ripple[i % 8] for i in range(30)]
    return [Reading(i * 60, v) for i, v in enumerate(levels)]


def make(cls, readings, cfg=CFG):
    node = cls(cfg)
    for r in readings:
        node.on_reading(r)
    return node


def layer_of(frame):
    p = protocol.decode(frame)
    return p.layer >> 4 if p.type == PacketType.CURVE else 0


def cut_points(frames):
    """{condition: window capacity in bytes} for the first contact."""
    ends, total = [], 0
    for f in frames:
        total += len(f)
        ends.append(total)
    of = {n: [i for i, f in enumerate(frames) if layer_of(f) == n] for n in (1, 2, 3)}
    mid = lambda i: ends[i] - len(frames[i]) // 2
    return {
        "before alert": len(frames[0]) - 1,
        "immediately after alert": ends[0],
        "during L1": mid(of[1][0]),
        "immediately after L1": ends[of[1][-1]],
        "during L2": mid(of[2][len(of[2]) // 2]),
        "between L2 and L3": ends[of[2][-1]],
        "during L3": mid(of[3][len(of[3]) // 2]),
        "after complete transmission": ends[-1],
    }


def deliver(node, server, frames, now, capacity, cfg=CFG):
    sent, arrived, _ = transmit(frames, Window(0, 0, now, 5.0, capacity), cfg)
    ack = None
    for i in arrived:
        ack = server.receive(frames[i], now) or ack
    node.on_ack(ack)
    return len(arrived)


def matrix(cls, gap_s=600):
    data = storm()
    now = data[-1].t_s
    rows = []
    probe = make(cls, data).plan_contact(500, now)
    for name, capacity in cut_points(probe).items():
        node, server = make(cls, data), Server(CFG)
        frames = node.plan_contact(500, now)
        n = deliver(node, server, frames, now, capacity)
        v = server.view(1)
        got = [layer_of(f) for f in frames[:n]]
        rmse = curve_rmse(v.curve, data)
        row = {
            "scheduler": cls.name, "cut": name, "capacity_B": capacity,
            "frames_received": f"{n}/{len(frames)}",
            "L1/L2/L3_frames": "/".join(str(got.count(x)) for x in (1, 2, 3)),
            "identifiable": v.alert is not None, "stage": v.stage.name,
            "coarse_valid": v.coarse_complete, "refinement_points": v.refinement_points,
            "fine_reconstruction": v.coarse_complete and v.refinement_points > 0,
            "missing": "+".join(v.missing) or "none", "rmse_m": None if rmse is None else round(rmse, 4),
            "points_held": len(v.curve),
        }
        before = dict(v.curve)
        contacts = 0
        while server.view(1).stage != Stage.COMPLETE and contacts < 10:
            contacts += 1
            later = now + contacts * gap_s
            deliver(node, server, node.plan_contact(500, later), later, 10 ** 6)
        after = server.view(1)
        row.update({"last_valid_preserved": all(dict(after.curve).get(t) == x for t, x in before.items()),
                    "resumes_to_complete": after.stage == Stage.COMPLETE, "resume_contacts": contacts})
        rows.append(row)
    return rows


def all_cuts(cls, seeds):
    """Cut after every k whole frames, on sensor states from generated scenarios."""
    checks = dict(states=0, cuts=0, alert_first=0, false_complete=0, coarse_missing=0,
                  held_point_changed=0, resume_failed=0)
    errors = {"COARSE": [], "PARTIAL_FINE": [], "COMPLETE": []}
    paired = []                       # (coarse, half refinements, complete) per event
    for seed in range(seeds):
        readings, truth = generate_scenario(seed, CFG)
        for true in truth.events:
            data = [r for r in readings if r.t_s <= true.end_s + 600]
            node = make(cls, data)
            if not node.events:
                continue
            now = data[-1].t_s
            base = copy.deepcopy(node)
            frames = base.plan_contact(CFG.plan_limit_bytes, now)
            curves = [(protocol.decode(f), i) for i, f in enumerate(frames)
                      if protocol.decode(f).type == PacketType.CURVE]
            if not curves:
                continue
            checks["states"] += 1
            ids = list(node.events)
            held_before = {e: {} for e in ids}
            server = Server(CFG)
            for k in range(1, len(frames) + 1):
                server.receive(frames[k - 1], now)
                checks["cuts"] += 1
                checks["alert_first"] += protocol.decode(frames[0]).type == PacketType.ALERT
                for e in ids:
                    v = server.view(e)
                    mine = [i for p, i in curves if p.event_id == e]
                    l1 = [i for p, i in curves if p.event_id == e and p.layer >> 4 == 1]
                    if v.stage == Stage.COMPLETE and (not mine or max(mine) >= k):
                        checks["false_complete"] += 1
                    if l1 and max(l1) < k and not v.coarse_complete:
                        checks["coarse_missing"] += 1
                    now_held = dict(v.curve)
                    checks["held_point_changed"] += any(now_held.get(t) != x
                                                        for t, x in held_before[e].items())
                    held_before[e] = now_held
            # resume after a cut in the middle of the queue
            resumed, gateway = copy.deepcopy(node), Server(CFG)
            queue = resumed.plan_contact(CFG.plan_limit_bytes, now)
            ack = None
            for f in queue[:len(queue) // 2]:
                ack = gateway.receive(f, now) or ack
            resumed.on_ack(ack)
            for n in range(1, 11):
                ack = None
                for f in resumed.plan_contact(CFG.plan_limit_bytes, now + 600 * n):
                    ack = gateway.receive(f, now + 600 * n) or ack
                resumed.on_ack(ack)
            checks["resume_failed"] += any(gateway.view(e).stage != Stage.COMPLETE for e in ids)
            # controlled error by stage: newest event, refinements taken in this scheduler's order
            ev_id = max(ids, key=lambda e: node.events[e][0].start_t_s)
            own = node.events[ev_id][1]
            coarse = [frames[i] for p, i in curves if p.event_id == ev_id and p.layer >> 4 == 1]
            fine = [frames[i] for p, i in curves if p.event_id == ev_id and p.layer >> 4 >= 2]
            if not coarse or not fine:
                continue
            values = []
            for stage, part in (("COARSE", coarse), ("PARTIAL_FINE", coarse + fine[:(len(fine) + 1) // 2]),
                                ("COMPLETE", coarse + fine)):
                points = {}
                for f in part:
                    for age, cm in protocol.decode_curve(protocol.decode(f).payload):
                        points[now - age] = cm / 100
                values.append(curve_rmse(sorted(points.items()), own))
                errors[stage].append(values[-1])
            paired.append(values)
    checks["alert_first_%"] = round(100 * checks.pop("alert_first") / max(1, checks["cuts"]), 2)
    stage_rows = [{"scheduler": cls.name, "stage": s, "events": len(v),
                   "mean_rmse_m": round(mean(v), 4), "median_rmse_m": round(median(v), 4)}
                  for s, v in errors.items() if v]
    worse = sum(c > a + 1e-12 for a, _, c in paired)
    return {"scheduler": cls.name, **checks, "events_complete_worse_than_coarse": worse,
            "events_paired": len(paired)}, stage_rows


def write(name, rows):
    with open(f"{OUT}/{name}", "w", newline="") as f:
        out = csv.DictWriter(f, fieldnames=list(rows[0]))
        out.writeheader()
        out.writerows(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=200)
    args = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    rows, checks, stages = [], [], []
    for cls in (OurStrategy, AdaptiveStrategy):
        rows += matrix(cls)
        c, s = all_cuts(cls, args.seeds)
        checks.append(c)
        stages += s
    write("prefix_matrix.csv", rows)
    write("prefix_all_cuts.csv", checks)
    write("error_by_stage.csv", stages)
    for r in rows + checks + stages:
        print(r)


if __name__ == "__main__":
    main()
