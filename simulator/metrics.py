import numpy as np

from common import Reading
from sensor.detector import EventDetector


def detection_summary(records, truth, tol_s: int = 60):
    """Score early watches and confirmed events SEPARATELY.
    records: (watch_log, confirm_log) from the detector, each [(t_s, event_id)]. Delays are seconds after the true threshold
    crossing; negative means the detector was early."""
    out = {}
    for kind, log in zip(("watch", "confirmed"), records):
        times = [t for t, _ in log]
        delays, missed, matched = [], 0, set()
        for true in truth.events:
            inside = [t for t in times if true.onset_s - tol_s <= t <= true.end_s + tol_s]
            matched.update(inside)
            if inside:
                delays.append(min(inside) - true.crossing_s)
            else:
                missed += 1
        out[kind] = {"delays_s": delays, "missed": missed,
                     "false": sum(t not in matched for t in times)}
    return out


def warning_metrics(evidence, truth, within_s: int = 7200, tol_s: int = 60):
    """One rule for every strategy. evidence: what the server holds at or above l_warn.
    delays: true threshold crossing -> first arrival of matching evidence.
    false: separate observation times that match no true event."""
    delays, quick, matched = [], 0, set()
    for true in truth.events:
        inside = [e for e in evidence if true.onset_s - tol_s <= e.when_s <= true.end_s + tol_s]
        matched.update(e.when_s for e in inside)
        if inside:
            delays.append(min(e.arrived_s for e in inside) - true.crossing_s)
            quick += delays[-1] <= within_s
    unmatched = sorted({e.when_s for e in evidence} - matched)
    false = sum(1 for i, t in enumerate(unmatched) if i == 0 or t - unmatched[i - 1] > 300)
    return {"delays": delays, "delivered": len(delays), "quick": quick,
            "events": len(truth.events), "false": false}


def peak_errors(points, truth, tol_s: int = 60):
    """True peak minus the highest level the server holds inside each event (metres)."""
    out = []
    for true in truth.events:
        held = [v for t, v in points.items() if true.onset_s - tol_s <= t <= true.end_s + tol_s]
        if held:
            out.append(abs(true.peak_m - max(held)))
    return out


class ReceiverDetector:
    """Baselines send readings, not alerts. So the SERVER applies the same detector to whatever
    it holds, and notes when each watch / confirmation first became visible to it."""

    def __init__(self, cfg):
        self.cfg, self.known = cfg, 0
        self.first = {"watch": {}, "confirmed": {}}     # detection time -> arrival time

    def update(self, points: dict, now_s: int):
        if len(points) == self.known:
            return
        self.known = len(points)
        high = [t for t, v in points.items() if v >= self.cfg.recovery_level_m]
        if not high:
            return
        near = set()
        for t in high:
            near.update(range(t // 3600 - 1, t // 3600 + 2))
        det = EventDetector(self.cfg)
        for t in sorted(t for t in points if t // 3600 in near):
            det.update(Reading(t, points[t]))
        for kind, log in (("watch", det.watch_log), ("confirmed", det.confirm_log)):
            for when, _ in log:
                self.first[kind].setdefault(when, now_s)


def alert_times(first: dict, truth, tol_s: int = 60):
    """first: {time the alert refers to: arrival}. Returns (delays per true event or None,
    false alerts counted as clusters more than 300 s apart)."""
    delays, matched = [], set()
    for true in truth.events:
        inside = [w for w in first if true.onset_s - tol_s <= w <= true.end_s + tol_s]
        matched.update(inside)
        delays.append(min(first[w] for w in inside) - true.crossing_s if inside else None)
    rest = sorted(set(first) - matched)
    return delays, sum(1 for i, w in enumerate(rest) if i == 0 or w - rest[i - 1] > 300)


def event_rmse(points: dict, true, truth, near=None):
    """RMSE (m) of the server's linear reconstruction over one true event; None if it holds
    fewer than two points inside the event."""
    times = sorted(t for t in points if true.onset_s - 600 <= t <= true.end_s + 600)
    if sum(true.onset_s <= t <= true.end_s for t in times) < 2:
        return None
    step = truth.step_s
    span = np.arange(true.onset_s // step, min(true.end_s // step + 1, len(truth.curve)))
    estimate = np.interp(span * step, times, [points[t] for t in times])
    actual = np.asarray(truth.curve)[span]
    keep = np.ones(len(actual), dtype=bool)
    if near:                      # (levels, band): only samples close to a threshold
        keep = np.any([np.abs(actual - level) <= near[1] for level in near[0]], axis=0)
        if not keep.any():
            return None
    return float(np.sqrt(np.mean((actual[keep] - estimate[keep]) ** 2)))
