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


def time_to_alert(server_alerts, truth):
    """Seconds from true threshold crossing to server alert."""
    raise NotImplementedError  # Phase 2, Member 1


def critical_events_delivered(server_alerts, truth):
    raise NotImplementedError


def peak_and_crossing_error(reconstruction, truth):
    raise NotImplementedError


def prefix_pass_rate(frames, truth):
    """Decode every prefix of the frame list and check the Section 6.4 assertions."""
    raise NotImplementedError
