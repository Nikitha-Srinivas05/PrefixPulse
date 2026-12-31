"""One run, every evaluation metric. Definitions: docs/EVALUATION.md. Nothing is combined into a score."""
import numpy as np

import protocol
from common import PacketType
from sensor.node import OurStrategy
from simulator.metrics import event_rmse, warning_metrics
from simulator.retention_metrics import RetentionRecorder, curve_rmse
from simulator.run_experiments import simulate

NAN = float("nan")
METRICS = (
    # communication
    "total_bytes", "payload_bytes", "overhead_bytes", "ack_bytes", "efficiency_pct", "windows",
    "retx_bytes", "ack_success_pct",
    # delivery
    "warned_pct", "crit_delivery_pct", "crit_delay_min", "alert_delay_min", "alert_delivery_pct",
    "l1_pct", "fine_pct", "complete_pct", "incomplete_pct", "t_coarse_min", "t_complete_min",
    "resumed_coarse_pct", "resumed_complete_pct",
    # reconstruction
    "rmse_final_m", "mse_vs_readings_cm2",
    # scheduling
    "priority_violations", "status_ahead_pct", "fine_starved_pct", "bg_delivered_pct", "bg_age_min",
    "fine_gain_cm2_per_byte",
    # safety
    "false_complete", "duplicates",
)


def pct(a, b):
    return 100 * a / b if b else NAN


def med(values):
    return float(np.median(values)) / 60 if values else NAN


def frame_class(frame):
    """0 alert, 1 L1 / degradation, 2 refinement, 3 background. None for STATUS."""
    p = protocol.decode(frame)
    if p.type == PacketType.ALERT:
        return 0
    if p.type == PacketType.CURVE:
        return 1 if p.layer >> 4 <= 1 else 2
    return {PacketType.DEGRADATION: 1, PacketType.BACKGROUND: 3}.get(p.type)


def run_metrics(cls, readings, truth, windows, cfg):
    ours = issubclass(cls, OurStrategy)
    rec, ages = RetentionRecorder(cfg), []
    c = dict(frames=0, acks=0, acks_ok=0, violations=0, curve_q=0, status_first=0,
             bg_contacts=0, gain=0.0, gain_bytes=0)
    held = {}            # event id -> (points {t: level}, layers)

    def tap(kind, now, node, server, **d):
        if kind != "contact":
            return
        frames = d["frames"]
        c["frames"] += len(d["sent"])
        if d["ack"]:
            c["acks"] += 1
            c["acks_ok"] += bool(d["acked"])
        classes = [x for x in map(frame_class, frames) if x is not None]
        c["violations"] += classes != sorted(classes)
        if any(PacketType(f[0] >> 4) == PacketType.CURVE for f in frames):
            c["curve_q"] += 1
            c["status_first"] += PacketType(frames[0][0] >> 4) == PacketType.STATUS
        c["bg_contacts"] += any(PacketType(frames[i][0] >> 4) == PacketType.BACKGROUND
                                for i in d["arrived"])
        if not ours:
            return
        rec.observe(node, server, now)
        if node.resume.background_t_s >= 0:
            ages.append(now - node.resume.background_t_s)
        # value per byte: MSE drop in contacts where an event gained refinements and no L1 point
        new_bytes = {}
        for i in d["arrived"]:
            p = protocol.decode(frames[i])
            if p.type == PacketType.CURVE and p.event_id and i not in d["deferred"]:
                new_bytes.setdefault(p.event_id, []).append((p.layer >> 4, len(frames[i])))
        for ev_id, items in new_bytes.items():
            if ev_id not in node.events:
                continue
            data = node.events[ev_id][1]
            after = {t: v[0] for t, v in server.event_points.get(ev_id, {}).items()}
            before = held.get(ev_id, {})
            if all(layer >= 2 for layer, _ in items) and set(after) - set(before):
                a, b = curve_rmse(sorted(before.items()), data), curve_rmse(sorted(after.items()), data)
                if a is not None and b is not None:
                    c["gain"] += (a * a - b * b) * 1e4
                    c["gain_bytes"] += sum(size for _, size in items)
            held[ev_id] = after

    _, server, acc = simulate(cls, readings, windows, cfg, tap=tap)
    crossing = [t for t in truth.events if t.crossing_s is not None]
    w = warning_metrics(server.evidence, type(truth)(truth.step_s, truth.curve, crossing))
    crit = [t for t in crossing if t.peak_m >= cfg.l_crit]
    cw = warning_metrics(server.evidence, type(truth)(truth.step_s, truth.curve, crit))
    rmse = [e for e in (event_rmse(server.points, t, truth) for t in truth.events) if e is not None]
    row = dict.fromkeys(METRICS, NAN)
    row.update(
        total_bytes=acc.total_bytes, overhead_bytes=c["frames"] * cfg.overhead_bytes,
        payload_bytes=acc.sent_bytes - c["frames"] * cfg.overhead_bytes, ack_bytes=acc.ack_bytes,
        efficiency_pct=pct(acc.new_received_bytes, acc.total_bytes), windows=len(windows),
        retx_bytes=acc.retx_bytes, ack_success_pct=pct(c["acks_ok"], c["acks"]),
        warned_pct=pct(w["delivered"], w["events"]), alert_delay_min=med(w["delays"]),
        crit_delivery_pct=pct(cw["delivered"], cw["events"]), crit_delay_min=med(cw["delays"]),
        rmse_final_m=float(np.mean(rmse)) if rmse else NAN,
        priority_violations=c["violations"], status_ahead_pct=pct(c["status_first"], c["curve_q"]),
        bg_delivered_pct=pct(c["bg_contacts"], len(windows)), duplicates=server.duplicates)
    if not ours:
        return row
    m = rec.summary(server)
    mses, starved, with_fine = [], 0, 0
    for (ev_id, _), r in rec.events.items():
        view = server.view(ev_id)
        value = curve_rmse(view.curve, r["data"])
        if value is not None:
            mses.append(value * value * 1e4)
        if r["coarse_s"] is not None and view.stage.name != "ALERT_ONLY":
            if view.stage.name != "COMPLETE":
                with_fine += 1
                starved += view.refinement_points == 0
    row.update(
        alert_delivery_pct=pct(m["alert"], m["events"]), l1_pct=pct(m["coarse"], m["events"]),
        fine_pct=pct(m["fine_have"], m["fine_total"]), complete_pct=pct(m["complete"], m["events"]),
        incomplete_pct=pct(m["incomplete"], m["events"]), t_coarse_min=med(m["t_coarse"]),
        t_complete_min=med(m["t_complete"]),
        resumed_coarse_pct=pct(m["resumed_coarse"], m["interrupted"]),
        resumed_complete_pct=pct(m["resumed_complete"], m["interrupted"]),
        mse_vs_readings_cm2=float(np.mean(mses)) if mses else NAN,
        fine_starved_pct=pct(starved, with_fine), bg_age_min=med(ages),
        fine_gain_cm2_per_byte=c["gain"] / c["gain_bytes"] if c["gain_bytes"] else NAN,
        false_complete=m["false_complete"])
    return row
