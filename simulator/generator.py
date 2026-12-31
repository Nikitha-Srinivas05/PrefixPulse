"""Synthetic water levels. Truth is built every truth_step_s, then sampled every
sample_period_s, so every sampling interval sees the same events. All times in seconds."""
import math
import random
from dataclasses import dataclass, field
from common import Reading
from config import Config, DEFAULT

HORIZON_S = 3 * 24 * 3600


@dataclass
class TrueEvent:
    shape: str
    onset_s: int
    end_s: int
    crossing_s: int = None     # first time the clean curve reaches l_warn
    peak_s: int = 0
    peak_m: float = 0.0


@dataclass
class Truth:
    step_s: int
    curve: list                                  # clean level at each truth step
    events: list = field(default_factory=list)
    spikes: list = field(default_factory=list)   # start times of false spikes


def _baseline(t):
    return 2.0 + 0.3 * math.sin(2 * math.pi * t / 86400)


def _bump(t, start, rise, fall, height):
    """Triangle: linear up over `rise` seconds, then linear down over `fall`."""
    d = t - start
    if 0 <= d <= rise:
        return height * d / rise
    if rise < d < rise + fall:
        return height * (1 - (d - rise) / fall)
    return 0.0


def generate_scenario(seed: int, cfg: Config = DEFAULT, horizon_s: int = HORIZON_S,
                      duration_scale: float = 1.0, height_scale: float = 1.0):
    """Return (readings, truth): one each of flash, slow, surge, spike and overlapping."""
    rng = random.Random(f"scenario-{seed}")
    step = cfg.truth_step_s
    curve = [_baseline(i * step) for i in range(horizon_s // step)]
    observed = curve[:]
    truth = Truth(step, curve)
    shapes = ["flash", "slow", "surge", "spike", "overlap"]
    rng.shuffle(shapes)
    slot = horizon_s // len(shapes)

    for n, shape in enumerate(shapes):
        start = (n * slot + rng.randrange(3600, slot // 2)) // step * step
        if shape == "spike":
            for i in range(start // step, (start + 60) // step):
                observed[i] += 1.5           # sensor glitch: NOT part of the truth
            truth.spikes.append(start)
            continue
        if shape == "flash":
            parts = [(0, rng.randint(600, 1200), 3600, rng.uniform(3.8, 4.6))]
        elif shape == "slow":
            parts = [(0, rng.randint(3600, 7200), 7200, rng.uniform(3.2, 3.8))]
        elif shape == "surge":
            half = rng.randint(6, 9) * 10    # 120 to 180 s in total
            parts = [(0, half, half, rng.uniform(3.2, 3.8))]
        else:
            parts = [(0, 600, 900, rng.uniform(3.4, 3.8)), (1200, 600, 3600, rng.uniform(3.8, 4.4))]
        # sweep knobs, applied after the random draws so scale 1.0 reproduces the unscaled runs exactly
        if duration_scale != 1.0 or height_scale != 1.0:
            s = lambda v: int(round(v * duration_scale / step)) * step
            parts = [(s(off), s(rise), s(fall), 2.0 + (peak - 2.0) * height_scale)
                     for off, rise, fall, peak in parts]
        end = start + max(off + rise + fall for off, rise, fall, _ in parts)
        for i in range(start // step, min(end // step + 1, len(curve))):
            t = i * step
            add = max(_bump(t, start + off, rise, fall, peak - _baseline(start + off + rise))
                      for off, rise, fall, peak in parts)
            curve[i] += add
            observed[i] += add
        ev = TrueEvent(shape, start, end)
        span = range(start // step, min(end // step + 1, len(curve)))
        top = max(span, key=lambda i: curve[i])
        ev.peak_s, ev.peak_m = top * step, curve[top]
        ev.crossing_s = next((i * step for i in span if curve[i] >= cfg.l_warn), None)
        truth.events.append(ev)

    noisy = [v + rng.gauss(0, cfg.noise_std_m) for v in observed]
    every = cfg.sample_period_s // step
    readings = [Reading(i * step, noisy[i]) for i in range(0, len(noisy), every)]
    return readings, truth
