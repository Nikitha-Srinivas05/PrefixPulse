"""Phase 4 retention metrics. Every share is over SENSOR events (watches and confirmed events the
sensor stored), not over true events; missed detections are measured by metrics.warning_metrics.
Definitions: docs/PHASE4.md. Nothing here is combined into a single score."""
import numpy as np

from sensor.builder import build_layers
from server.server import Stage


class RetentionRecorder:
    """Call observe() from simulate(on_contact=...), then summary() once."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.events = {}            # (id, start) -> record
        self.false_complete = 0     # claims of "complete now" with a sensor point missing

    def observe(self, node, server, now_s):
        for ev_id, (ev, data) in node.events.items():
            r = self.events.setdefault((ev_id, ev.start_t_s), {
                "ev": ev, "data": data, "alert_s": None, "coarse_s": None,
                "complete_s": None, "interrupted": False})
            view = server.view(ev_id)
            if view.stage == Stage.COMPLETE and view.complete_as_of == now_s:
                need = {t for layer in build_layers(data, self.cfg) for t, _ in layer}
                self.false_complete += not need <= set(server.event_points.get(ev_id, {}))
            age = now_s - ev.start_t_s
            if view.alert is not None and r["alert_s"] is None:
                r["alert_s"] = age
            if view.coarse_complete and r["coarse_s"] is None:
                r["coarse_s"] = age
            if view.stage == Stage.COMPLETE and r["complete_s"] is None:
                r["complete_s"] = age
        # interrupted: a curve frame of the event was queued this contact and is still unconfirmed
        for kind, ev_id, what, key in node.resume.in_flight.values():
            if kind == "curve" and ev_id in node.events \
                    and not set(what) <= node.resume.points.get(ev_id, set()):
                self.events[(ev_id, node.events[ev_id][0].start_t_s)]["interrupted"] = True

    def summary(self, server) -> dict:
        """Counts and lists, so that runs can be pooled."""
        out = dict(events=len(self.events), alert=0, coarse=0, fine_have=0, fine_total=0,
                   complete=0, incomplete=0, interrupted=0, resumed_coarse=0,
                   resumed_complete=0, identity_checked=0, identity_ok=0,
                   t_alert=[], t_coarse=[], t_complete=[],
                   false_complete=self.false_complete)
        for (ev_id, start), r in self.events.items():
            view = server.view(ev_id)
            got_alert, coarse = r["alert_s"] is not None, r["coarse_s"] is not None
            complete = view.stage == Stage.COMPLETE and view.start_t_s is not None
            out["alert"] += got_alert
            out["coarse"] += coarse
            out["complete"] += complete
            out["incomplete"] += coarse and not complete
            layers = build_layers(r["data"], self.cfg)
            fine = {t for t, _ in layers[1] + layers[2]}
            out["fine_total"] += len(fine)
            out["fine_have"] += len(fine & set(server.event_points.get(ev_id, {})))
            if r["interrupted"]:
                out["interrupted"] += 1
                out["resumed_coarse"] += coarse
                out["resumed_complete"] += complete
            if got_alert:
                out["identity_checked"] += 1
                out["identity_ok"] += len(server.starts[ev_id]) == 1
            for name in ("alert", "coarse", "complete"):
                if r[name + "_s"] is not None:
                    out["t_" + name].append(r[name + "_s"])
        return out


def curve_rmse(curve, readings):
    """RMSE (m) of linear interpolation through received points against the sensor's readings,
    over the readings' own span. None with fewer than two points (nothing is filled in)."""
    if len(curve) < 2:
        return None
    t = np.array([r.t_s for r in readings])
    estimate = np.interp(t, [p[0] for p in curve], [p[1] for p in curve])
    return float(np.sqrt(np.mean((estimate - [r.level_m for r in readings]) ** 2)))
