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
