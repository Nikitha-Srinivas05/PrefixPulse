"""Statistics, tables and charts from results/evaluation/raw.csv.   python -m evaluation.report"""
import csv

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from evaluation.common_metrics import METRICS
from evaluation.evaluate import ABLATION, ALL, OUT, STRATEGIES

SAFETY = ("priority_violations", "false_complete")
PAIRED = ("complete_pct", "fine_pct", "l1_pct", "crit_delay_min", "t_complete_min", "rmse_final_m",
          "mse_vs_readings_cm2", "fine_gain_cm2_per_byte", "total_bytes", "resumed_complete_pct",
          "fine_starved_pct", "bg_age_min")


def write(name, rows):
    with open(f"{OUT}/{name}", "w", newline="") as f:
        out = csv.DictWriter(f, fieldnames=list(rows[0]))
        out.writeheader()
        out.writerows(rows)


def load():
    data = {}
    with open(f"{OUT}/raw.csv") as f:
        for r in csv.DictReader(f):
            data.setdefault((r["config"], r["strategy"]), {})[int(r["seed"])] = r
    return data


def boot(v, rng):
    means = v[rng.integers(0, len(v), (4000, len(v)))].mean(axis=1)
    return np.percentile(means, [2.5, 97.5])


def signflip_p(d, rng, n=20000):
    """Paired randomisation test of mean difference = 0."""
    if not np.any(d):
        return 1.0
    seen = abs(d.mean())
    hits = 0
    for _ in range(n // 2000):
        signs = rng.choice((-1.0, 1.0), (2000, len(d)))
        hits += int((np.abs((signs * d).mean(axis=1)) >= seen - 1e-12).sum())
    return (hits + 1) / (n + 1)


def paired(data, rng, a, b, configs):
    rows = []
    for config in configs:
        for m in PAIRED:
            d = np.array([float(data[(config, a)][s][m]) - float(data[(config, b)][s][m])
                          for s in data[(config, a)]])
            d = d[np.isfinite(d)]
            if not len(d):
                continue
            lo, hi = boot(d, rng)
            rows.append(dict(comparison=f"{a} - {b}", config=config, metric=m, seeds=len(d),
                             mean_diff=round(float(d.mean()), 5), ci95_lo=round(float(lo), 5),
                             ci95_hi=round(float(hi), 5), p=signflip_p(d, rng)))
    order = sorted(range(len(rows)), key=lambda i: rows[i]["p"])      # Holm over the whole family
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (len(rows) - rank) * rows[i]["p"]))
        rows[i]["p_holm"] = round(running, 5)
        rows[i]["significant_5pct"] = running < 0.05
    return rows


def chart(name, summary, metrics, configs, labels, title):
    fig, axes = plt.subplots(len(metrics), 1, figsize=(max(7, len(configs) * .65), 3.4 * len(metrics)),
                             squeeze=False)
    for ax, (metric, ylabel) in zip(axes[:, 0], metrics):
        width = 0.8 / len(labels)
        for k, label in enumerate(labels):
            got = [(i, summary[(c, label, metric)]) for i, c in enumerate(configs)
                   if (c, label, metric) in summary]
            if not got:
                continue
            y = [r["mean"] for _, r in got]
            err = [[r["mean"] - r["ci95_lo"] for _, r in got], [r["ci95_hi"] - r["mean"] for _, r in got]]
            ax.bar([i + (k - (len(labels) - 1) / 2) * width for i, _ in got], y, width,
                   yerr=err, label=label, capsize=2)
        ax.set_xticks(range(len(configs)), configs, rotation=35, ha="right", fontsize=8)
        ax.set_ylabel(ylabel, fontsize=8)
        ax.legend(fontsize=7)
    fig.suptitle(title + "  (simulated, mean over 200 seeds, 95% CI)", fontsize=10)
    fig.tight_layout()
    fig.savefig(f"{OUT}/{name}.png", dpi=120)
    plt.close(fig)


def main():
    data, rng = load(), np.random.default_rng(0)
    summary, table = [], {}
    for (config, label), by_seed in data.items():
        for m in METRICS:
            v = np.array([float(r[m]) for r in by_seed.values()])
            v = v[np.isfinite(v)]
            if not len(v):
                continue
            lo, hi = boot(v, rng)
            p5, p25, p75, p95 = np.percentile(v, [5, 25, 75, 95])
            row = dict(config=config, strategy=label, metric=m, seeds=len(v), mean=round(float(v.mean()), 4),
                       median=round(float(np.median(v)), 4), sd=round(float(v.std(ddof=1)), 4),
                       p5=round(float(p5), 4), p25=round(float(p25), 4), p75=round(float(p75), 4),
                       p95=round(float(p95), 4), ci95_lo=round(float(lo), 4), ci95_hi=round(float(hi), 4))
            summary.append(row)
            table[(config, label, m)] = row
    write("summary.csv", summary)
    main_pairs = paired(data, rng, "B3_adaptive_rdo", "B1_fixed", list(ALL))
    write("paired_adaptive_vs_fixed.csv", main_pairs)
    write("paired_status_ablation.csv",
          paired(data, rng, "ablation_status_yields", "B3_adaptive_rdo", ABLATION))

    cap = ["capacity_40", "capacity_60", "base", "capacity_150", "capacity_300"]
    three = ["fifo_reference", "B1_fixed", "B3_adaptive_rdo"]
    two = three[1:]
    chart("1_baselines", table, [("warned_pct", "events warned %"), ("complete_pct", "complete %")],
          cap, three, "Baseline comparison")
    chart("2_critical_latency", table, [("crit_delay_min", "min (delivered only)"),
          ("crit_delivery_pct", "critical delivered %")], cap, three, "Critical events")
    chart("3_reconstruction_error", table, [("rmse_final_m", "RMSE m"), ("mse_vs_readings_cm2", "MSE cm2")],
          cap, three, "Reconstruction error")
    chart("4_byte_efficiency", table, [("efficiency_pct", "new bytes / total %"), ("total_bytes", "bytes")],
          cap, three, "Byte efficiency")
    chart("5_progressive_retention", table, [("l1_pct", "L1 %"), ("fine_pct", "fine points %"),
          ("complete_pct", "complete %")], cap, two, "Progressive retention")
    chart("6_recovery", table, [("resumed_coarse_pct", "resumed to L1 %"),
          ("resumed_complete_pct", "resumed to complete %")],
          ["base", "recovery_1_6h", "recovery_1_3d", "unstable_channel"], two, "Recovery success")
    chart("7_starvation", table, [("fine_starved_pct", "L1 but no refinement %"),
          ("bg_age_min", "background age min")], cap, two, "Fairness and starvation")
    chart("8_interruption_sensitivity", table, [("warned_pct", "warned %"), ("complete_pct", "complete %")],
          ["stable_channel", "base", "unstable_channel", "recovery_1_6h", "recovery_1_3d",
           "gap_30min", "gap_4h"], three, "Interruption sensitivity")

    keys = ("warned_pct", "crit_delivery_pct", "crit_delay_min", "l1_pct", "complete_pct", "rmse_final_m",
            "total_bytes", "efficiency_pct")
    lines = ["| config | strategy | " + " | ".join(keys) + " |", "|---" * (len(keys) + 2) + "|"]
    for config in ALL:
        for label in STRATEGIES:
            if (config, label) in data:
                lines.append(f"| {config} | {label} | " + " | ".join(
                    str(round(table[(config, label, k)]["mean"], 3)) if (config, label, k) in table else "-"
                    for k in keys) + " |")
    with open(f"{OUT}/tables.md", "w") as f:
        f.write("\n".join(lines) + "\n")

    print("BASE")
    for m in METRICS:
        print(m, " | ".join(f"{s[:8]}={table[('base', s, m)]['mean']}" for s in STRATEGIES
                             if ("base", s, m) in table))
    for m in PAIRED:
        rows = [r for r in main_pairs if r["metric"] == m]
        up = sum(r["significant_5pct"] and r["mean_diff"] > 0 for r in rows)
        down = sum(r["significant_5pct"] and r["mean_diff"] < 0 for r in rows)
        print("PAIRED", m, "configs", len(rows), "sig+", up, "sig-", down,
              "range", min(r["mean_diff"] for r in rows), max(r["mean_diff"] for r in rows))
    with open(f"{OUT}/paired_status_ablation.csv") as f:
        for r in csv.DictReader(f):
            if r["significant_5pct"] == "True":
                print("STATUS", r["config"], r["metric"], r["mean_diff"], r["p_holm"])
    for s in STRATEGIES:
        for m in SAFETY:
            print("SAFETY", s, m, sum(float(r[m]) for (c, l), d in data.items() if l == s
                                      for r in d.values() if r[m] != "nan"))
    for c in ALL:
        print("CFG", c, " ".join(f"{table[(c, s, 'complete_pct')]['mean']:.1f}" for s in two),
              " ".join(f"{table[(c, s, 'l1_pct')]['mean']:.1f}" for s in two))


if __name__ == "__main__":
    main()
