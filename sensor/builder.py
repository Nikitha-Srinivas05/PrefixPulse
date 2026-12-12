"""Turns an event's readings into progressive PLA layers, and quiet data into a summary.
Points are (t_s, level_cm) with ABSOLUTE times; ages are computed when a frame is made."""
from config import Config, DEFAULT


def _cm(level_m: float) -> int:
    return max(0, min(0xFFFF, round(level_m * 100)))


def simplify(readings, eps: float, cfg: Config = DEFAULT) -> set:
    """Top-down Douglas-Peucker with vertical error. The bound is tighter near l_warn.
    Returns kept indexes. A smaller eps always keeps a superset of a larger one."""
    if not readings:
        return set()
    keep = {0, len(readings) - 1}
    stack = [(0, len(readings) - 1)]
    while stack:
        i, j = stack.pop()
        a, b = readings[i], readings[j]
        worst, at = 1.0, None
        for k in range(i + 1, j):
            r = readings[k]
            line = a.level_m + (b.level_m - a.level_m) * (r.t_s - a.t_s) / (b.t_s - a.t_s)
            near = abs(r.level_m - cfg.l_warn) <= cfg.near_threshold_band
            score = abs(r.level_m - line) / (eps * (cfg.eps_near_factor if near else 1.0))
            if score > worst:
                worst, at = score, k
        if at is not None:
            keep.add(at)
            stack += [(i, at), (at, j)]
    return keep


def build_layers(readings, cfg: Config = DEFAULT):
    """[L1, L2, L3] point lists. L1 always holds the peak; L2 and L3 hold only new points."""
    if not readings:
        return [[], [], []]
    peak = max(range(len(readings)), key=lambda i: readings[i].level_m)
    have, layers = set(), []
    for n, eps in enumerate((cfg.eps_coarse, cfg.eps_mid, cfg.eps_fine)):
        keep = simplify(readings, eps, cfg) | ({peak} if n == 0 else set())
        layers.append([(readings[i].t_s, _cm(readings[i].level_m)) for i in sorted(keep - have)])
        have |= keep
    return layers


def build_background(readings, cfg: Config = DEFAULT):
    """One packet's worth of points describing recent data."""
    eps = cfg.eps_mid
    keep = simplify(readings, eps, cfg)
    while len(keep) > cfg.background_max_points:
        eps *= 1.5
        keep = simplify(readings, eps, cfg)
    return [(readings[i].t_s, _cm(readings[i].level_m)) for i in sorted(keep)]
