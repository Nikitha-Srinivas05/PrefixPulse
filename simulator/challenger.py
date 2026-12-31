"""EXPERIMENTAL challenger: rank L2/L3 by threshold-crossing-time error reduction per byte
(MSE gain breaks ties). Not used by the sensor.  python -m simulator.challenger [--seeds 200]"""
import argparse
import csv
import dataclasses
import os

import numpy as np

import protocol
from config import DEFAULT
from sensor import scheduler as sch
from sensor.builder import build_layers
from sensor.node import PRE_EVENT_S, AdaptiveStrategy
from simulator.channel import generate_windows
from simulator.generator import HORIZON_S, generate_scenario
from simulator.rdo_check import fine_specs
from simulator.run_experiments import simulate

OUT = "results/retention"


def crossing(points: dict, level: float):
    """First time linear interpolation through {t: level} reaches the level, or None."""
    ts = sorted(points)
    for i, t in enumerate(ts):
        if points[t] >= level:
            if not i:
                return t
            a = ts[i - 1]
            return a + (t - a) * (level - points[a]) / (points[t] - points[a])
    return None


def crossing_error(points, true_s, span_s, level):
    got = crossing(points, level)
    return span_s if got is None else abs(got - true_s)


def rank_crossing(fine, readings, known, cfg):
    level_at = {e: {r.t_s: r.level_m for r in d} for e, d in readings.items()}
    series = {e: (np.array([r.t_s for r in d]), np.array([r.level_m for r in d]), np.ones(len(d)))
              for e, d in readings.items()}
    expect = {e: {t: protocol.wire_level(v) for t, v in k.items()} for e, k in known.items()}
    added = [sch.candidate_points(s, level_at[s.event_id]) for s in fine]
    parents = [sch.parents_of(s, fine) for s in fine]
    order, done = [], set()
    while len(order) < len(fine):
        def score(i):
            e = fine[i].event_id
            after = {**expect[e], **added[i]}
            true_s = crossing(level_at[e], cfg.l_warn)
            span = series[e][0][-1] - series[e][0][0]
            timing = 0.0 if true_s is None else (crossing_error(expect[e], true_s, span, cfg.l_warn)
                                                 - crossing_error(after, true_s, span, cfg.l_warn))
            mse = sch.distortion(*series[e], expect[e]) - sch.distortion(*series[e], after)
            size = sch.frame_size(fine[i], cfg)
            return (max(0.0, timing) / size, mse / size)
        best = max((i for i in range(len(fine)) if i not in done and all(p in done for p in parents[i])),
                   key=score)
        expect[fine[best].event_id].update(added[best])
        done.add(best)
        order.append(fine[best])
    return order


class CrossingStrategy(AdaptiveStrategy):
    name = "challenger_crossing"

    def _order(self, budget_bytes, specs, due):
        alerts, coarse, fine, background = specs
        readings = {e: d for e, (_, d) in self.events.items()}
        known = {}
        for e in {s.event_id for s in fine}:
            times = set(self.resume.points.get(e, ()))
            times |= {t for s in coarse if s.event_id == e and s.note[0] == "curve" for t in s.note[2]}
            known[e] = {r.t_s: r.level_m for r in readings[e] if r.t_s in times}
        try:
            fine = rank_crossing(fine, readings, known, self.cfg)
        except (sch.RdoError, KeyError, ValueError):
            self._count_fallback()
        return sch.plan_contact_fixed(budget_bytes, alerts, coarse, fine, background, due, self.cfg)


def compare(diffs, rng):
    d = np.array(diffs)
    means = d[rng.integers(0, len(d), (2000, len(d)))].mean(axis=1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return dict(n=len(d), crossing_minus_mse=round(float(d.mean()), 5), ci95_lo=round(float(lo), 5),
                ci95_hi=round(float(hi), 5))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=200)
    seeds, cfg = ap.parse_args().seeds, DEFAULT
    os.makedirs(OUT, exist_ok=True)
    rng = np.random.default_rng(0)
    isolated, system = {}, {}
    for seed in range(seeds):
        readings, truth = generate_scenario(seed, cfg)
        # isolated: alert and L1 held, first k bytes of refinements, no channel
        per_seed = {}
        for true in truth.events:
            data = [r for r in readings if true.onset_s - PRE_EVENT_S <= r.t_s <= true.end_s + 600]
            layers = build_layers(data, cfg)
            fine = fine_specs(layers, data[-1].t_s)
            if not fine or true.crossing_s is None:
                continue
            l1 = {t: cm / 100 for t, cm in layers[0]}
            orders = (sch.rank_fine_rdo(fine, {1: data}, {1: l1}, cfg),
                      rank_crossing(fine, {1: data}, {1: {t: v for t, v in l1.items()}}, cfg))
            for budget in (50, 100, 150):
                values = []
                for order in orders:
                    held, used = dict(l1), 0
                    for spec in order:
                        used += sch.frame_size(spec, cfg)
                        if used > budget:
                            break
                        for age, cm in protocol.decode_curve(spec.payload):
                            held[data[-1].t_s - age] = cm / 100
                    values.append(crossing_error(held, true.crossing_s, true.end_s - true.onset_s, cfg.l_warn))
                per_seed.setdefault(budget, []).append(values[1] - values[0])
        for budget, d in per_seed.items():
            isolated.setdefault(budget, []).append(float(np.mean(d)))
        # end to end
        for budget in (60, 100, 150):
            windows = list(generate_windows(seed, HORIZON_S, budget, cfg))
            values = []
            for cls in (AdaptiveStrategy, CrossingStrategy):
                _, server, _ = simulate(cls, readings, windows, cfg)
                errors = []
                for true in truth.events:
                    if true.crossing_s is None:
                        continue
                    held = {t: v for t, v in server.points.items()
                            if true.onset_s - PRE_EVENT_S <= t <= true.end_s}
                    errors.append(crossing_error(held, true.crossing_s, true.end_s - true.onset_s, cfg.l_warn))
                values.append(float(np.mean(errors)))
            system.setdefault(budget, []).append(values[1] - values[0])
    rows = [dict(test="isolated_fine_bytes", budget_B=b, unit="s", **compare(d, rng)) for b, d in isolated.items()]
    rows += [dict(test="end_to_end_capacity", budget_B=b, unit="s", **compare(d, rng)) for b, d in system.items()]
    with open(f"{OUT}/challenger.csv", "w", newline="") as f:
        out = csv.DictWriter(f, fieldnames=list(rows[0]))
        out.writeheader()
        out.writerows(rows)
    for r in rows:
        print(r)


if __name__ == "__main__":
    main()
