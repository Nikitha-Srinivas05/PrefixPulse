"""200-seed paired evaluation.
    python -m evaluation.evaluate [--seeds 200] [--max-seconds 280]   # rerun until 'complete'
Writes results/evaluation/raw.csv and experiment_config.json. Then: python -m evaluation.report"""
import argparse
import csv
import dataclasses
import json
import os
import time

from config import DEFAULT
from sensor.node import AdaptiveStrategy, OurStrategy
from simulator.baselines import FifoStrategy
from simulator.channel import generate_windows
from simulator.generator import HORIZON_S, generate_scenario
from simulator.sweeps import CONFIGS
from evaluation.common_metrics import METRICS, run_metrics

OUT = "results/evaluation"
# name -> (mean capacity, Config overrides, scenario overrides); 5 events per horizon
ALL = dict(CONFIGS)
ALL["event_frequency_x2"] = (100, {}, {"horizon_s": HORIZON_S // 2})
ALL["event_frequency_x0.5"] = (100, {}, {"horizon_s": HORIZON_S * 2})
ABLATION = ("base", "capacity_40", "capacity_60", "capacity_150", "capacity_300")
# label -> (class, extra Config overrides)
STRATEGIES = {
    "fifo_reference": (FifoStrategy, {}),
    "B1_fixed": (OurStrategy, {}),
    "B3_adaptive_rdo": (AdaptiveStrategy, {}),        # B2 and B3 are the same code path
    "ablation_status_yields": (AdaptiveStrategy, {"status_yields": True}),
}


def one(config, label, seed):
    budget, over, scenario = ALL[config]
    cls, extra = STRATEGIES[label]
    cfg = dataclasses.replace(DEFAULT, **over, **extra)
    readings, truth = generate_scenario(seed, cfg, **scenario)
    windows = list(generate_windows(seed, scenario.get("horizon_s", HORIZON_S), budget, cfg))
    return run_metrics(cls, readings, truth, windows, cfg)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=200)
    ap.add_argument("--max-seconds", type=float, default=10 ** 9)
    args = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    with open(f"{OUT}/experiment_config.json", "w") as f:
        json.dump({"seeds": list(range(args.seeds)), "configs": ALL,
                   "strategies": {k: [v[0].name, v[1]] for k, v in STRATEGIES.items()},
                   "defaults": dataclasses.asdict(DEFAULT)}, f, indent=2)
    path, began, done = f"{OUT}/raw.csv", time.time(), set()
    if os.path.exists(path):
        with open(path) as f:
            done = {(r["config"], r["strategy"], int(r["seed"])) for r in csv.DictReader(f)}
    with open(path, "a", newline="") as f:
        out = csv.DictWriter(f, fieldnames=("config", "strategy", "seed") + METRICS)
        if not done:
            out.writeheader()
        for config in ALL:
            for seed in range(args.seeds):
                for label in STRATEGIES:
                    if label.startswith("ablation") and config not in ABLATION:
                        continue
                    if (config, label, seed) in done:
                        continue
                    if time.time() - began > args.max_seconds:
                        return print("partial; run again", len(done))
                    out.writerow({"config": config, "strategy": label, "seed": seed,
                                  **one(config, label, seed)})
                    done.add((config, label, seed))
    print("complete", len(done))


if __name__ == "__main__":
    main()
