"""One-factor-at-a-time sweeps around a 100 B base, one sensor and one gateway.
    python -m simulator.sweeps [--seeds 200] [--max-seconds 280]   # rerun until it says 'complete'
    python -m simulator.sweeps --report
Raw per-seed values: results/retention/sweep_raw.csv. The unit of analysis is the seed."""
import argparse
import csv
import dataclasses
import json
import os
import time

import numpy as np

from config import DEFAULT
from sensor.node import AdaptiveStrategy, OurStrategy
from simulator.baselines import FifoStrategy
from simulator.channel import generate_windows
from simulator.generator import HORIZON_S, generate_scenario
from simulator.metrics import event_rmse, warning_metrics
from simulator.retention_metrics import RetentionRecorder
from simulator.run_experiments import simulate

OUT = "results/retention"
BASE_BUDGET = 100
STRATEGIES = (FifoStrategy, OurStrategy, AdaptiveStrategy)   # adaptive == plain-MSE RDO

# name -> (mean capacity, Config overrides, scenario overrides)
CONFIGS = {
    "base": (100, {}, {}),
    "capacity_40": (40, {}, {}), "capacity_60": (60, {}, {}),
    "capacity_150": (150, {}, {}), "capacity_300": (300, {}, {}),
    "duration_fixed_6s": (100, {"window_dur_s": (6.0, 6.0)}, {}),
    "duration_wide_1_11s": (100, {"window_dur_s": (1.0, 11.0)}, {}),
    "gap_30min": (100, {"window_gap_mean_s": 1800.0}, {}),
    "gap_4h": (100, {"window_gap_mean_s": 14400.0}, {}),
    "event_duration_x0.5": (100, {}, {"duration_scale": 0.5}),
    "event_duration_x2": (100, {}, {"duration_scale": 2.0}),
    "event_height_x0.8": (100, {}, {"height_scale": 0.8}),
    "event_height_x1.3": (100, {}, {"height_scale": 1.3}),
    "refinements_fewer": (100, {"eps_mid": 0.2, "eps_fine": 0.06}, {}),
    "refinements_more": (100, {"eps_mid": 0.05, "eps_fine": 0.015}, {}),
    "stable_channel": (100, {"packet_loss": 0.0, "ack_loss": 0.0, "outage_prob": 0.0}, {}),
    "unstable_channel": (100, {"packet_loss": 0.2, "ack_loss": 0.5, "outage_prob": 0.1}, {}),
    "recovery_1_6h": (100, {"outage_min_s": 3600, "long_outage_s": 6 * 3600, "outage_prob": 0.15}, {}),
    "recovery_1_3d": (100, {"outage_min_s": 86400, "long_outage_s": 3 * 86400, "outage_prob": 0.15}, {}),
}
METRICS = ("warned_pct", "alert_delay_min", "rmse_final_m", "bytes", "efficiency_pct",
           "alert_delivery_pct", "l1_pct", "fine_pct", "complete_pct", "incomplete_pct",
           "resumed_coarse_pct", "resumed_complete_pct", "identity_pct", "t_coarse_min",
           "t_complete_min", "bg_age_min", "duplicates",
           "false_complete")


def pct(a, b):
    return 100 * a / b if b else float("nan")


def med(values, scale=60):
    return float(np.median(values)) / scale if values else float("nan")


def one(cls, seed, name):
    budget, over, scenario = CONFIGS[name]
    cfg = dataclasses.replace(DEFAULT, **over)
    readings, truth = generate_scenario(seed, cfg, **scenario)
    windows = list(generate_windows(seed, HORIZON_S, budget, cfg))
    ours = issubclass(cls, OurStrategy)
    recorder, ages = RetentionRecorder(cfg), []

    def on_contact(node, server, now):
        if ours:
            recorder.observe(node, server, now)
            if node.resume.background_t_s >= 0:
                ages.append(now - node.resume.background_t_s)

    _, server, account = simulate(cls, readings, windows, cfg, on_contact)
    # a scaled-down event may never reach l_warn: it cannot be "warned", so it is left out here
    crossing = [t for t in truth.events if t.crossing_s is not None]
    w = warning_metrics(server.evidence, dataclasses.replace(truth, events=crossing))
    errors = [e for e in (event_rmse(server.points, t, truth) for t in truth.events) if e is not None]
    row = dict.fromkeys(METRICS, float("nan"))
    row.update(warned_pct=pct(w["delivered"], w["events"]), alert_delay_min=med(w["delays"]),
               rmse_final_m=float(np.mean(errors)) if errors else float("nan"),
               bytes=account.total_bytes,
               efficiency_pct=pct(account.new_received_bytes, account.total_bytes),
               duplicates=server.duplicates)
    if ours:
        m = recorder.summary(server)
        row.update(alert_delivery_pct=pct(m["alert"], m["events"]), l1_pct=pct(m["coarse"], m["events"]),
                   fine_pct=pct(m["fine_have"], m["fine_total"]),
                   complete_pct=pct(m["complete"], m["events"]),
                   incomplete_pct=pct(m["incomplete"], m["events"]),
                   resumed_coarse_pct=pct(m["resumed_coarse"], m["interrupted"]),
                   resumed_complete_pct=pct(m["resumed_complete"], m["interrupted"]),
                   identity_pct=pct(m["identity_ok"], m["identity_checked"]),
                   false_complete=m["false_complete"], t_coarse_min=med(m["t_coarse"]), t_complete_min=med(m["t_complete"]),
                   bg_age_min=med(ages))
    return row


def run(seeds, max_seconds):
    path, began = f"{OUT}/sweep_raw.csv", time.time()
    done = set()
    if os.path.exists(path):
        with open(path) as f:
            done = {(r["config"], r["strategy"], int(r["seed"])) for r in csv.DictReader(f)}
    with open(path, "a", newline="") as f:
        out = csv.DictWriter(f, fieldnames=("config", "strategy", "seed") + METRICS)
        if not done:
            out.writeheader()
        for name in CONFIGS:
            for seed in range(seeds):
                for cls in STRATEGIES:
                    if (name, cls.name, seed) in done:
                        continue
                    if time.time() - began > max_seconds:
                        return print("partial; run again")
                    out.writerow({"config": name, "strategy": cls.name, "seed": seed,
                                  **one(cls, seed, name)})
    print("complete")


def ci(values, rng):
    means = values[rng.integers(0, len(values), (2000, len(values)))].mean(axis=1)
    return np.percentile(means, [2.5, 97.5])


def write(name, rows):
    with open(f"{OUT}/{name}", "w", newline="") as f:
        out = csv.DictWriter(f, fieldnames=list(rows[0]))
        out.writeheader()
        out.writerows(rows)


def report():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    with open(f"{OUT}/sweep_raw.csv") as f:
        raw = list(csv.DictReader(f))
    data = {}
    for r in raw:
        data.setdefault((r["config"], r["strategy"]), {})[int(r["seed"])] = r
    rng = np.random.default_rng(0)
    summary, paired = [], []
    for (name, strategy), by_seed in data.items():
        for m in METRICS:
            v = np.array([float(r[m]) for r in by_seed.values()])
            v = v[np.isfinite(v)]
            if not len(v):
                continue
            lo, hi = ci(v, rng)
            summary.append(dict(config=name, strategy=strategy, metric=m, seeds=len(v),
                                mean=round(v.mean(), 4), median=round(float(np.median(v)), 4),
                                sd=round(v.std(ddof=1), 4), ci95_lo=round(lo, 4), ci95_hi=round(hi, 4)))
    for name in CONFIGS:
        a, b = data[(name, "ours_adaptive")], data[(name, "ours_fixed")]
        for m in ("rmse_final_m", "complete_pct", "fine_pct", "t_complete_min", "alert_delay_min"):
            d = np.array([float(a[s][m]) - float(b[s][m]) for s in a])
            d = d[np.isfinite(d)]
            lo, hi = ci(d, rng)
            paired.append(dict(config=name, metric=m, seeds=len(d), adaptive_minus_fixed=round(d.mean(), 5),
                               ci95_lo=round(lo, 5), ci95_hi=round(hi, 5),
                               excludes_zero=bool(lo > 0 or hi < 0)))
    write("sweep_summary.csv", summary)
    write("sweep_paired.csv", paired)
    table = {(r["config"], r["strategy"], r["metric"]): r for r in summary}
    for metric, title in (("warned_pct", "True events warned (%)"), ("l1_pct", "Events with complete L1 (%)"),
                          ("complete_pct", "Events complete (%)"), ("rmse_final_m", "Final RMSE (m)")):
        fig, ax = plt.subplots(figsize=(12, 4.5))
        names = list(CONFIGS)
        for offset, cls in zip((-0.2, 0, 0.2), STRATEGIES):
            points = [(i, table.get((n, cls.name, metric))) for i, n in enumerate(names)]
            points = [(i, r) for i, r in points if r]
            if points:
                y = [r["mean"] for _, r in points]
                err = [[r["mean"] - r["ci95_lo"] for _, r in points], [r["ci95_hi"] - r["mean"] for _, r in points]]
                ax.errorbar([i + offset for i, _ in points], y, yerr=err, fmt="o", ms=4, label=cls.name)
        ax.set_xticks(range(len(names)), names, rotation=60, ha="right", fontsize=8)
        ax.set_title(title + ": mean over seeds, 95% bootstrap CI (simulated)")
        ax.legend(fontsize=8)
        fig.tight_layout()
        fig.savefig(f"{OUT}/sweep_{metric}.png", dpi=130)
        plt.close(fig)
    base = {m: table[("base", "ours_adaptive", m)]["mean"] for m in METRICS if ("base", "ours_adaptive", m) in table}
    print(json.dumps(base))
    for n in CONFIGS:
        print(n, " | ".join(f"{c.name}: " + " ".join(
            str(table[(n, c.name, m)]["mean"]) if (n, c.name, m) in table else "-"
            for m in ("warned_pct", "l1_pct", "complete_pct", "rmse_final_m")) for c in STRATEGIES))
    for r in paired:
        if r["excludes_zero"]:
            print("PAIRED", r["config"], r["metric"], r["adaptive_minus_fixed"], r["ci95_lo"], r["ci95_hi"])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=200)
    ap.add_argument("--max-seconds", type=float, default=10 ** 9)
    ap.add_argument("--report", action="store_true")
    args = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    report() if args.report else run(args.seeds, args.max_seconds)
