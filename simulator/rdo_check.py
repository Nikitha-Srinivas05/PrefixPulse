"""Direct test of the fine-layer ordering:  python -m simulator.rdo_check
For each true event, the sensor has the alert and L1; we deliver the first k fine frames in
each order and measure error against the noise-free truth. No channel involved."""
import csv
import dataclasses
import os
from statistics import mean

import numpy as np

import protocol
from config import DEFAULT
from sensor.builder import build_layers
from sensor.scheduler import frame_size, rank_fine_rdo
from sensor.node import PRE_EVENT_S, Spec
from common import PacketType
from simulator.generator import generate_scenario

ORDERS = {"fixed": None, "rdo_plain": 1.0, "rdo_threshold_w2": 2.0, "rdo_threshold_w4": 4.0}


def fine_specs(layers, now_s):
    out = []
    for layer, points in enumerate(layers[1:], start=2):
        pending = [(now_s - t, cm, t) for t, cm in points]
        for n, chunk in enumerate(protocol.split_curve(pending)):
            payload = protocol.encode_curve([(a, cm) for a, cm, _ in chunk])
            out.append(Spec(PacketType.CURVE, 1, layer << 4 | n, payload,
                            ("curve", 1, tuple(t for _, _, t in chunk), None)))
    return out


def evaluate(seeds, noise, cfg=DEFAULT):
    cfg = dataclasses.replace(cfg, noise_std_m=noise)
    results = {name: {} for name in ORDERS}            # byte budget -> [rmse]
    budgets = (0, 50, 100, 150, 250, 400)
    for seed in range(seeds):
        readings, truth = generate_scenario(seed, cfg)
        curve = np.asarray(truth.curve)
        for true in truth.events:
            data = [r for r in readings if true.onset_s - PRE_EVENT_S <= r.t_s <= true.end_s + 600]
            layers = build_layers(data, cfg)
            fine = fine_specs(layers, data[-1].t_s)
            l1 = {t: cm / 100 for t, cm in layers[0]}
            span = np.arange(true.onset_s // truth.step_s, true.end_s // truth.step_s + 1)
            span = span[span < len(curve)]
            for name, weight in ORDERS.items():
                order = fine if weight is None else rank_fine_rdo(
                    fine, {1: data}, {1: l1},
                    dataclasses.replace(cfg, rdo_threshold_weight=weight))
                for budget in budgets:
                    held, used = dict(l1), 0
                    for spec in order:
                        used += frame_size(spec, cfg)
                        if used > budget:
                            break
                        for age_cm in protocol.decode_curve(spec.payload):
                            held[data[-1].t_s - age_cm[0]] = age_cm[1] / 100
                    ts = sorted(held)
                    estimate = np.interp(span * truth.step_s, ts, [held[t] for t in ts])
                    rmse = float(np.sqrt(np.mean((curve[span] - estimate) ** 2)))
                    results[name].setdefault(budget, []).append(rmse)
    return [{"noise_m": noise, "order": name, "fine_budget_B": b, "mean_rmse_m": round(mean(v), 4),
             "events": len(v)} for name, by in results.items() for b, v in by.items()]


def main():
    os.makedirs("results/phase3_final", exist_ok=True)
    rows = evaluate(200, DEFAULT.noise_std_m) + evaluate(200, 0.10)
    with open("results/phase3_final/rdo_check.csv", "w", newline="") as f:
        out = csv.DictWriter(f, fieldnames=list(rows[0]))
        out.writeheader()
        out.writerows(rows)
    for r in rows:
        print("  ".join(str(v) for v in r.values()))


if __name__ == "__main__":
    main()
