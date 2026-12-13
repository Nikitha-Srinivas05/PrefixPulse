"""One command for the table and plots:
    python -m simulator.run_experiments            # 200 seeds
    python -m simulator.run_experiments --seeds 20 # quick check
Writes summary.csv and three plots to results/phase3_final/."""
import argparse
import csv
import dataclasses
import os
from statistics import median

from config import DEFAULT
from sensor.node import AdaptiveStrategy, OurStrategy
from server.server import Server
from simulator.baselines import BASELINES
from simulator.accounting import Account
from simulator.channel import ack_survives, generate_windows, transmit
from simulator.generator import HORIZON_S, generate_scenario
from simulator.metrics import (ReceiverDetector, alert_times, event_rmse, peak_errors,
                              warning_metrics)
import protocol

STRATEGIES = BASELINES + [OurStrategy, AdaptiveStrategy]


def simulate(cls, readings, windows, cfg=DEFAULT, on_contact=None, tap=None):
    """One strategy over one scenario. The node is never told the window capacity."""
    """tap(kind, t_s, **data), if given, only observes; it never changes the run."""
    node, server, account, i = cls(cfg), Server(cfg), Account(), 0
    for w in windows:
        while i < len(readings) and readings[i].t_s <= w.start_s:
            node.on_reading(readings[i])
            if tap:
                tap("reading", readings[i].t_s, node=node, server=server, reading=readings[i])
            i += 1
        frames = node.plan_contact(cfg.plan_limit_bytes, w.start_s)
        sent, arrived, used = transmit(frames, w, cfg)
        ack, acked, deferred = None, [], set()
        for n in arrived:
            before = server.deferred
            ack = server.receive(frames[n], w.start_s) or ack
            if server.deferred > before:
                deferred.add(n)
        if ack:
            account.ack_bytes += len(ack)
            if ack_survives(w, cfg):
                node.on_ack(ack)
                acked = protocol.decode_ack(ack)[2]
        account.contact(frames, sent, arrived, used, set(acked), w.start_s, deferred)
        if tap:
            tap("contact", w.start_s, node=node, server=server, window=w, frames=frames,
                sent=sent, arrived=arrived, deferred=deferred, ack=ack, acked=list(acked))
        if on_contact:
            on_contact(node, server, w.start_s)
    return node, server, account


def run(cls, readings, windows, cfg=DEFAULT):
    """(server, uplink airtime + ACK bytes)."""
    _, server, account = simulate(cls, readings, windows, cfg)
    return server, account.total_bytes


def one_run(cls, readings, truth, windows, cfg):
    ours = issubclass(cls, OurStrategy)
    derived = None if ours else ReceiverDetector(cfg)
    first_rmse, background_age = {}, []

    def on_contact(node, server, now_s):
        if derived:
            derived.update(server.points, now_s)
        for k, true in enumerate(truth.events):
            if k not in first_rmse and now_s >= true.onset_s:
                value = event_rmse(server.points, true, truth)
                if value is not None:
                    first_rmse[k] = value
        if ours and node.resume.background_t_s >= 0:
            background_age.append(now_s - node.resume.background_t_s)

    node, server, account = simulate(cls, readings, windows, cfg, on_contact)
    if ours:       # alerts carry the sensor's own watch / confirmed state
        first = {"watch": {}, "confirmed": {}}
        for e in server.evidence:
            kinds = {"watch": ("watch",), "confirmed": ("watch", "confirmed")}.get(e.kind, ())
            for kind in kinds:
                first[kind][e.when_s] = min(e.arrived_s, first[kind].get(e.when_s, e.arrived_s))
    else:
        first = derived.first
    return node, server, account, first, first_rmse, background_age


def evaluate(budget, seeds, cfg=DEFAULT):
    def empty():
        return {"delays": [], "delivered": 0, "quick": 0, "events": 0, "false": 0, "peak": [],
                "critical": 0, "critical_got": 0, "watch": [], "watch_false": 0, "confirmed": [],
                "confirmed_false": 0, "rmse_first": [], "rmse_final": [], "bg_age": [],
                "fallbacks": 0, "rmse_threshold": [], **{k: 0 for k in Account.KEYS + ("total_bytes",)}}

    variants = [(c.name, c, cfg) for c in STRATEGIES]
    variants.append(("ours_adaptive_w2", AdaptiveStrategy,
                     dataclasses.replace(cfg, rdo_threshold_weight=2.0)))
    totals = {name: empty() for name, _, _ in variants}
    for seed in range(seeds):
        readings, truth = generate_scenario(seed, cfg)
        windows = list(generate_windows(seed, HORIZON_S, budget, cfg))
        for name, cls, variant_cfg in variants:
            node, server, account, first, first_rmse, ages = one_run(
                cls, readings, truth, windows, variant_cfg)
            t = totals[name]
            m = warning_metrics(server.evidence, truth)
            t["delays"] += m["delays"]
            for key in ("delivered", "quick", "events", "false"):
                t[key] += m[key]
            for true in truth.events:
                if true.peak_m >= cfg.l_crit:
                    t["critical"] += 1
                    t["critical_got"] += bool(warning_metrics(
                        server.evidence, type(truth)(truth.step_s, truth.curve, [true]))["delivered"])
            for kind in ("watch", "confirmed"):
                delays, false = alert_times(first[kind], truth)
                t[kind] += delays
                t[kind + "_false"] += false
            for k, true in enumerate(truth.events):
                final = event_rmse(server.points, true, truth)
                if final is not None:
                    t["rmse_final"].append(final)
                near = event_rmse(server.points, true, truth,
                                  ((cfg.l_warn, cfg.l_crit), cfg.near_threshold_band))
                if near is not None:
                    t["rmse_threshold"].append(near)
                if k in first_rmse:
                    t["rmse_first"].append(first_rmse[k])
            t["peak"] += peak_errors(server.points, truth)
            t["bg_age"] += ages
            t["fallbacks"] += getattr(node, "rdo_fallbacks", 0)
            for key in Account.KEYS + ("total_bytes",):
                t[key] += getattr(account, key)

    rows = []
    for name, t in totals.items():
        d = sorted(t["delays"])
        q = lambda f: round(d[int(f * (len(d) - 1))] / 60, 1) if d else None
        mid = lambda values, scale=1, digits=3: (round(median(values) / scale, digits)
                                                 if values else None)
        row = {
            "budget_B": budget, "strategy": name,
            "median_delay_min": q(0.5), "p25_min": q(0.25), "p75_min": q(0.75),
            "events_warned_%": round(100 * t["delivered"] / t["events"], 1),
            "warned_within_2h_%": round(100 * t["quick"] / t["events"], 1),
            "critical_warned_%": round(100 * t["critical_got"] / max(1, t["critical"]), 1),
            "missed_%": round(100 - 100 * t["delivered"] / t["events"], 1),
            "false_per_run": round(t["false"] / seeds, 2),
        }
        for kind in ("watch", "confirmed"):
            got = [x for x in t[kind] if x is not None]
            row[f"{kind}_reached_%"] = round(100 * len(got) / len(t[kind]), 1)
            row[f"{kind}_median_min"] = mid(got, 60, 1)
            row[f"{kind}_false_per_run"] = round(t[kind + "_false"] / seeds, 2)
        row.update({
            "median_peak_err_m": mid(t["peak"]),
            "rmse_first_m": mid(t["rmse_first"]), "rmse_final_m": mid(t["rmse_final"]),
            "rmse_threshold_m": mid(t["rmse_threshold"]),
            "rmse_events_covered_%": round(100 * len(t["rmse_final"]) / t["events"], 1),
            "bg_age_median_min": mid(t["bg_age"], 60, 1),
            "rdo_fallbacks": t["fallbacks"],
            "bytes_per_run": round(t["total_bytes"] / seeds),
        })
        for key in Account.KEYS:
            row[key + "_per_run"] = round(t[key] / seeds, 1)
        rows.append(row)
    return rows


def plot_time_to_alert(rows):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(2, 2, figsize=(11, 7), sharex=True)
    for col, (kind, title) in enumerate((("watch", "EARLY WATCH"), ("confirmed", "CONFIRMED"))):
        for cls in STRATEGIES:
            mine = [r for r in rows if r["strategy"] == cls.name]
            style = dict(marker="o", ms=4, ls="-" if issubclass(cls, OurStrategy) else "--")
            if cls is AdaptiveStrategy:
                style.update(marker="x", ms=7, ls=":")
            x = [r["budget_B"] for r in mine]
            axes[0][col].plot(x, [r[f"{kind}_median_min"] for r in mine], label=cls.name, **style)
            axes[1][col].plot(x, [r[f"{kind}_reached_%"] for r in mine], **style)
        axes[0][col].set_title(f"Time to {title} (median min, events reached only)")
        axes[1][col].set_title(f"{title}: true events reached (%)")
        axes[1][col].set_xlabel("mean window capacity (bytes)")
    axes[0][0].set_yscale("log")
    axes[0][1].set_yscale("log")
    axes[0][0].legend(fontsize=8)
    fig.suptitle("Simulated. Solid: alerts from our sensor. Dashed: server-side detector on "
                 "baseline readings.", fontsize=10)
    fig.tight_layout()
    fig.savefig(f"{OUT}/time_to_alert.png", dpi=130)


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
    fig.savefig(f"{OUT}/compare.png", dpi=130)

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
    fig.savefig(f"{OUT}/storm.png", dpi=130)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=DEFAULT.n_seeds)
    args = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    rows = []
    for budget in DEFAULT.budgets:
        rows += evaluate(budget, args.seeds)
        print(f"budget {budget} B done", flush=True)
    write_outputs(rows)


OUT = "results/phase3_final"      # results/*.csv and *.png hold the earlier baseline


def write_outputs(rows):
    os.makedirs(OUT, exist_ok=True)
    with open(f"{OUT}/summary.csv", "w", newline="") as f:
        out = csv.DictWriter(f, fieldnames=list(rows[0]))
        out.writeheader()
        out.writerows(rows)
    show = ("budget_B", "strategy", "watch_median_min", "watch_reached_%",
            "confirmed_median_min", "confirmed_reached_%", "rmse_first_m", "bytes_per_run")
    print("  ".join(show))
    for r in rows:
        print("  ".join(str(r[k]) for k in show))
    plot(rows)
    plot_time_to_alert(rows)
    print(f"saved summary.csv, compare.png, time_to_alert.png, storm.png in {OUT}")


if __name__ == "__main__":
    main()
