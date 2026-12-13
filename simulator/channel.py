"""Contact windows and losses. Capacity is HIDDEN from the sender: it only learns
where the window ended from missing ACKs."""
import random
from dataclasses import dataclass
from config import Config, DEFAULT


@dataclass(frozen=True)
class Window:
    index: int
    seed: int
    start_s: int
    duration_s: float
    capacity_bytes: int     # never pass this to a strategy


def generate_windows(seed: int, horizon_s: int, budget_bytes: int, cfg: Config = DEFAULT):
    """Yield windows with random gaps and long outages. budget_bytes is the MEAN capacity."""
    rng = random.Random(f"windows-{seed}")
    lo, hi = cfg.window_dur_s
    t, i = 0.0, 0
    while True:
        if rng.random() < cfg.outage_prob:
            t += rng.uniform(cfg.outage_min_s, cfg.long_outage_s)
        else:
            t += rng.expovariate(1 / cfg.window_gap_mean_s)
        if t >= horizon_s:
            return
        dur = rng.uniform(lo, hi)
        yield Window(i, seed, int(t), dur, round(budget_bytes * dur / ((lo + hi) / 2)))
        i += 1


def transmit(frames, window: Window, cfg: Config = DEFAULT):
    """(indexes sent whole, indexes that arrived, bytes of airtime used)."""
    rng = random.Random(f"loss-{window.seed}-{window.index}")
    sent, arrived, used = [], [], 0
    for i, frame in enumerate(frames):
        if used + len(frame) > window.capacity_bytes:
            return sent, arrived, window.capacity_bytes      # cut off mid-packet
        used += len(frame)
        sent.append(i)
        if rng.random() >= cfg.packet_loss:
            arrived.append(i)
    return sent, arrived, used


def deliver(frames, window: Window, cfg: Config = DEFAULT):
    """Return (frames that arrived, bytes spent). A frame counts only if it fits entirely.
    Loss draws depend on window and position, so strategies face the same luck."""
    frames = list(frames)
    _, arrived, used = transmit(frames, window, cfg)
    return [frames[i] for i in arrived], used


def ack_survives(window: Window, cfg: Config = DEFAULT) -> bool:
    return random.Random(f"ack-{window.seed}-{window.index}").random() >= cfg.ack_loss
