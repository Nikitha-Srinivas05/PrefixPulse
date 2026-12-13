import numpy as np

import protocol
from common import PacketType
from config import Config, DEFAULT


def fairness_due(contacts_since_background_ack: int, cfg: Config = DEFAULT) -> bool:
    return contacts_since_background_ack >= cfg.routine_every_n_contacts


def priority_order(alerts, coarse, fine, background) -> list:
    """Strict order, always: alert, coarse, fine, background."""
    return list(alerts) + list(coarse) + list(fine) + list(background)


def build_queue(alerts, coarse, fine, background, due: bool,
                limit_bytes: int, size=len) -> list:
    """Frames to queue, in send order, within the sender's OWN queue limit (not the window,
    which it never knows). Alerts and coarse frames may use the whole limit. On a fairness
    turn, room for one background frame is kept free of FINE frames only, so a long fine
    backlog cannot push it out of the queue. Fairness gives an opportunity, not a delivery."""
    background = list(background)
    queue, used, blocked = [], 0, False
    for frame in list(alerts) + list(coarse):
        if used + size(frame) > limit_bytes:
            blocked = True          # a lower class must not overtake a waiting higher one
            break
        queue.append(frame)
        used += size(frame)
    held = size(background[0]) if due and background else 0
    for frame in [] if blocked else fine:
        if used + size(frame) > limit_bytes - held:
            break
        queue.append(frame)
        used += size(frame)
    for frame in background:
        if used + size(frame) > limit_bytes:
            break
        queue.append(frame)
        used += size(frame)
    return queue


def frame_size(spec, cfg: Config = DEFAULT) -> int:
    return len(spec.payload) + cfg.overhead_bytes


def plan_contact_fixed(budget_bytes: int, alerts, coarse, fine, background, due: bool,
                       cfg: Config = DEFAULT) -> list:
    """Fixed order: alert/status, L1, L2, L3, background. No value computation.
    budget_bytes is the sender's queue limit; the window size is unknown."""
    return build_queue(alerts, coarse, fine, background, due, budget_bytes,
                       size=lambda spec: frame_size(spec, cfg))


# --- rate-distortion ordering of fine refinements (L2, L3) ---------------------------

class RdoError(ValueError):
    """The distortion cannot be evaluated; the caller falls back to fixed order."""


def sample_weights(levels, cfg: Config = DEFAULT):
    """1.0 everywhere, rdo_threshold_weight within near_threshold_band of l_warn or l_crit."""
    levels = np.asarray(levels, dtype=float)
    near = ((np.abs(levels - cfg.l_warn) <= cfg.near_threshold_band)
            | (np.abs(levels - cfg.l_crit) <= cfg.near_threshold_band))
    return np.where(near, cfg.rdo_threshold_weight, 1.0)


def distortion(times, levels, weights, points) -> float:
    """Weighted mean squared error (m^2) of linear interpolation through points {t: level}."""
    if len(times) == 0 or not points or not np.sum(weights) > 0:
        raise RdoError("nothing to measure against")
    known = sorted(points)
    estimate = np.interp(times, known, [points[t] for t in known])
    d = float(np.sum(weights * (levels - estimate) ** 2) / np.sum(weights))
    if not np.isfinite(d):
        raise RdoError("non-finite distortion")
    return d


def _layer(spec) -> int:
    return spec.layer >> 4


def _span(spec):
    times = spec.note[2]
    return times[0], times[-1]


def parents_of(spec, fine) -> list:
    """An L3 frame needs EVERY pending L2 frame of its event, because the server applies a
    child only when the coarser layers are complete. (L1 is a higher class: queued earlier.)"""
    if _layer(spec) != 3:
        return []
    return [i for i, o in enumerate(fine) if o.event_id == spec.event_id and _layer(o) == 2]


def candidate_points(spec, level_at: dict) -> dict:
    """{time: level exactly as the server will decode it}. RdoError if the metadata is bad."""
    note = spec.note
    if not isinstance(note, tuple) or len(note) < 3 or note[0] != "curve":
        raise RdoError("not a curve candidate")
    if note[1] != spec.event_id or _layer(spec) not in (2, 3):
        raise RdoError("inconsistent event or layer")
    times = note[2]
    if not isinstance(times, tuple) or not times or list(times) != sorted(set(times)):
        raise RdoError("missing or unordered timestamps")
    if any(t not in level_at for t in times):
        raise RdoError("timestamp with no reading")
    try:
        decoded = protocol.decode_curve(spec.payload)
    except protocol.DecodeError as e:
        raise RdoError("bad payload") from e
    if len(decoded) != len(times):
        raise RdoError("payload and timestamps disagree")
    return {t: cm / 100 for t, (_, cm) in zip(times, decoded)}


def check_dependencies(coarse, fine) -> None:
    """A curve frame's flags say how many coarser frames of its event it needs."""
    for spec in fine:
        if spec.type != PacketType.CURVE:
            raise RdoError("not a curve candidate")
        have = sum(o.event_id == spec.event_id and o.type == PacketType.CURVE
                   and _layer(o) < _layer(spec)
                   for o in list(coarse) + list(fine))
        if spec.flags > have:
            raise RdoError("missing dependency")


def rank_fine_rdo(fine, readings, known, cfg: Config = DEFAULT, trace=None) -> list:
    """Greedy: repeatedly take the eligible frame with the largest distortion reduction per
    encoded byte, then recompute. readings: {event_id: [Reading]}. known: {event_id:
    {t: level}} = what the server should already have (ACKed or queued ahead).
    If nothing eligible helps, take the next eligible one in fixed order. A heuristic."""
    series, expect, level_at = {}, {}, {}
    for spec in fine:
        ev = spec.event_id
        if ev not in series:
            data = readings.get(ev) or []
            if not data:
                raise RdoError("no readings for event")
            levels = np.array([r.level_m for r in data])
            series[ev] = (np.array([r.t_s for r in data]), levels, sample_weights(levels, cfg))
            # reference = raw readings; reconstruction points = values as sent on the wire
            level_at[ev] = {r.t_s: r.level_m for r in data}
            expect[ev] = {t: protocol.wire_level(v) for t, v in (known.get(ev) or {}).items()}
    added = [candidate_points(s, level_at.get(s.event_id, {})) for s in fine]

    order, done = [], set()
    parents = [parents_of(s, fine) for s in fine]
    while len(order) < len(fine):
        eligible = [i for i in range(len(fine))
                    if i not in done and all(p in done for p in parents[i])]
        if not eligible:
            raise RdoError("unsatisfiable dependency")
        best, best_score = None, 0.0
        for i in eligible:
            ev = fine[i].event_id
            gain = (distortion(*series[ev], expect[ev])
                    - distortion(*series[ev], {**expect[ev], **added[i]}))
            score = gain / frame_size(fine[i], cfg)
            if score > best_score + 1e-15:
                best, best_score = i, score
        chosen = eligible[0] if best is None else best
        ev = fine[chosen].event_id
        expect[ev].update(added[chosen])
        done.add(chosen)
        order.append(fine[chosen])
        if trace is not None:
            trace.append((fine[chosen], best_score))
    return order


def plan_contact_greedy(budget_bytes: int, alerts, coarse, fine, background, due: bool,
                        readings, known, cfg: Config = DEFAULT, on_fallback=None) -> list:
    """Same classes as the fixed plan; only the order inside the fine class differs.
    budget_bytes is the sender's queue limit; the window size is unknown."""
    try:
        check_dependencies(coarse, fine)
        fine = rank_fine_rdo(fine, readings, known, cfg)
    except RdoError:
        if on_fallback:
            on_fallback()              # fine keeps its fixed L2-then-L3 order
    return plan_contact_fixed(budget_bytes, alerts, coarse, fine, background, due, cfg)
