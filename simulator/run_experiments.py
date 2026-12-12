"""One command for the table and plots:
    python -m simulator.run_experiments            # 200 seeds
    python -m simulator.run_experiments --seeds 20 # quick check
Writes results/summary.csv, results/compare.png and results/storm.png."""
import argparse
import csv
import os
from statistics import median

from config import DEFAULT
from sensor.node import OurStrategy
from server.server import Server
from simulator.baselines import BASELINES
from simulator.channel import ack_survives, deliver, generate_windows
from simulator.generator import HORIZON_S, generate_scenario
from simulator.metrics import peak_errors, warning_metrics

STRATEGIES = BASELINES + [OurStrategy]


def run(cls, readings, windows, cfg=DEFAULT):
    node, server, sent, ack_bytes, i = cls(cfg), Server(cfg), 0, 0, 0
    for w in windows:
        while i < len(readings) and readings[i].t_s <= w.start_s:
            node.on_reading(readings[i])
            i += 1
        arrived, used = deliver(node.plan_contact(cfg.plan_limit_bytes, w.start_s), w, cfg)
        sent += used
        ack = None
        for frame in arrived:
            ack = server.receive(frame, w.start_s) or ack
        if ack:
            ack_bytes += len(ack)
            if ack_survives(w, cfg):
                node.on_ack(ack)
    return server, sent + ack_bytes


def evaluate(budget, seeds, cfg=DEFAULT):
    totals = {c.name: {"delays": [], "delivered": 0, "quick": 0, "events": 0, "false": 0,
                       "peak": [], "bytes": 0, "confirmed": 0, "false_conf": 0} for c in STRATEGIES}
    for seed in range(seeds):
        readings, truth = generate_scenario(seed, cfg)
        windows = list(generate_windows(seed, HORIZON_S, budget, cfg))
        for cls in STRATEGIES:
            server, used = run(cls, readings, windows, cfg)
            t = totals[cls.name]
            m = warning_metrics(server.evidence, truth)
            t["delays"] += m["delays"]
            for key in ("delivered", "quick", "events", "false"):
                t[key] += m[key]
            c = warning_metrics([e for e in server.evidence if e.kind == "confirmed"], truth)
            t["confirmed"] += c["delivered"]
            t["false_conf"] += c["false"]
            t["peak"] += peak_errors(server.points, truth)
            t["bytes"] += used
    rows = []
    for name, t in totals.items():
        d = sorted(t["delays"])
        q = lambda f: round(d[int(f * (len(d) - 1))] / 60, 1) if d else None
        rows.append({
            "budget_B": budget, "strategy": name,
            "median_delay_min": q(0.5), "p25_min": q(0.25), "p75_min": q(0.75),
            "events_warned_%": round(100 * t["delivered"] / t["events"], 1),
            "warned_within_2h_%": round(100 * t["quick"] / t["events"], 1),
            "confirmed_%": round(100 * t["confirmed"] / t["events"], 1) if name.startswith("ours") else "",
            "false_per_run": round(t["false"] / seeds, 2),
            "false_confirmed_per_run": round(t["false_conf"] / seeds, 2) if name.startswith("ours") else "",
            "median_peak_err_m": round(median(t["peak"]), 3) if t["peak"] else None,
            "bytes_per_run": round(t["bytes"] / seeds),
        })
    return rows


def plot(rows, cfg=DEFAULT):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 2, figsize=(11, 4))
    for ax, key, title in ((axes[0], "warned_within_2h_%", "Events warned within 2 h (%)"),
                           (axes[1], "median_delay_min", "Median delay to warning (min, warned only)")):
        for cls in STRATEGIES:
            mine = [r for r in rows if r["strategy"] == cls.name]
            ax.plot([r["budget_B"] for r in mine], [r[key] for r in mine], marker="o", label=cls.name)
        ax.set_title(title)
        ax.set_xlabel("mean window capacity (bytes)")
    axes[0].legend()
    fig.tight_layout()
    fig.savefig("results/compare.png", dpi=130)

    # one storm: what the server holds, FIFO against ours, same windows
    # demo seed: first one with no long outage, so the picture shows the whole run
    def no_outage(seed):
        t = [0] + [w.start_s for w in generate_windows(seed, HORIZON_S, 100, cfg)] + [HORIZON_S]
        return max(b - a for a, b in zip(t, t[1:])) < cfg.outage_min_s
    seed = next(s for s in range(1, 1000) if no_outage(s))
    readings, truth = generate_scenario(seed, cfg)
    windows = list(generate_windows(seed, HORIZON_S, 100, cfg))
    fig, axes = plt.subplots(2, 1, figsize=(11, 6), sharex=True)
    for ax, cls in zip(axes, (BASELINES[0], OurStrategy)):
        server, _ = run(cls, readings, windows, cfg)
        ax.plot([r.t_s / 3600 for r in readings], [r.level_m for r in readings], lw=0.8,
                color="grey", label="sensor readings")
        held = sorted(server.points.items())
        ax.scatter([t / 3600 for t, _ in held], [v for _, v in held], s=12, label="server holds")
        for w in windows:
            ax.axvline(w.start_s / 3600, color="orange", alpha=0.3)
        ax.axhline(cfg.l_warn, color="red", ls="--", lw=0.8)
        ax.set_title(cls.name + " (orange = contact window, 100 B mean)")
        ax.set_ylabel("level (m)")
    axes[0].legend()
    axes[1].set_xlabel("hours")
    fig.tight_layout()
    fig.savefig("results/storm.png", dpi=130)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=DEFAULT.n_seeds)
    args = ap.parse_args()
    os.makedirs("results", exist_ok=True)
    rows = []
    for budget in DEFAULT.budgets:
        rows += evaluate(budget, args.seeds)
        print(f"budget {budget} B done", flush=True)
    with open("results/summary.csv", "w", newline="") as f:
        out = csv.DictWriter(f, fieldnames=list(rows[0]))
        out.writeheader()
        out.writerows(rows)
    for r in rows:
        print("  ".join(f"{v}" for v in r.values()))
    plot(rows)
    print("saved results/summary.csv, compare.png, storm.png")


if __name__ == "__main__":
    main()
