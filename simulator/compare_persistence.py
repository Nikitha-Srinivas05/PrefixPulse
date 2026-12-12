"""Time-window persistence vs a consecutive-sample rule on identical data.
    python -m simulator.compare_persistence
Detector-only results on synthetic data. No link, no packets."""
import dataclasses
import random

from common import Reading
from config import DEFAULT
from sensor.detector import EventDetector
from simulator.generator import generate_scenario
from simulator.metrics import detection_summary


class ConsecutiveDetector(EventDetector):
    """Comparator only: confirm after k surge readings in a row (k = 3)."""
    run = 0

    def _observe(self, t, x):
        out = super()._observe(t, x)
        self.run = self.run + 1 if out[1] else 0
        return out

    def _persisted(self, t, dt):
        return self.run >= 3


def evaluate(cls, noise_std_m, missing=0.0, seeds=200):
    cfg = dataclasses.replace(DEFAULT, noise_std_m=noise_std_m)
    delays, missed, false, total = [], 0, 0, 0
    for seed in range(seeds):
        readings, truth = generate_scenario(seed, cfg)
        rng = random.Random(f"missing-{seed}")
        det = cls(cfg)
        for r in readings:
            if rng.random() >= missing:
                det.update(Reading(r.t_s, r.level_m))
        s = detection_summary((det.watch_log, det.confirm_log), truth)["confirmed"]
        delays += s["delays_s"]
        missed += s["missed"]
        false += s["false"]
        total += len(truth.events)
    delays.sort()
    return delays[len(delays) // 2], missed / total, false / seeds


def main():
    print("noise(m) missing  rule          median delay(s)  unconfirmed share  extra confirms/run")
    for noise, missing in ((0.02, 0.0), (0.15, 0.0), (0.02, 0.2), (0.15, 0.2)):
        for name, cls in (("time-window", EventDetector), ("consecutive", ConsecutiveDetector)):
            d, m, f = evaluate(cls, noise, missing)
            print(f"{noise:<8} {missing:<8} {name:13s} {d:>15}  {m:>17.3f}  {f:>18.2f}")


if __name__ == "__main__":
    main()
