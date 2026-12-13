"""Event-store degradation ladder. Under memory pressure: drop fully ACKed closed events, then
degrade unconfirmed evidence one step at a time (lowest severity, then oldest): raw -> L2 -> L1
-> alert only. Every step is recorded and announced to the gateway."""
from common import EventStatus
from config import Config, DEFAULT
from sensor.builder import build_layers

KEEP_L2, KEEP_L1, ALERT_ONLY = 1, 2, 3


class RetentionManager:
    def __init__(self, cfg: Config = DEFAULT):
        self.cfg = cfg
        self.log = []                 # (event_id, action)

    def _over(self, node) -> bool:
        used = sum(len(data) for _, data in node.events.values())
        return used > self.cfg.pressure_threshold * self.cfg.buffer_capacity

    def _delivered(self, node, ev, data) -> bool:
        acked = node.resume.points.get(ev.id, set())
        return (ev.status == EventStatus.CLOSED and ev.id in node.resume.alerts
                and all(t in acked for layer in build_layers(data, self.cfg) for t, _ in layer))

    def enforce(self, node) -> None:
        if not self._over(node):
            return
        for ev_id, (ev, data) in list(node.events.items()):
            if self._over(node) and self._delivered(node, ev, data):
                del node.events[ev_id]
                self.log.append((ev_id, "dropped_acked"))
        while self._over(node):
            open_ = [v for v in node.events.values() if node.retained.get(v[0].id, 0) < ALERT_ONLY]
            if not open_:          # everything is alert-only: thin again to peak + latest
                for ev, data in node.events.values():
                    keep = {max(data, key=lambda r: r.level_m).t_s, data[-1].t_s}
                    data[:] = [r for r in data if r.t_s in keep]
                return
            ev, data = min(open_, key=lambda v: (v[0].severity, v[0].start_t_s))
            level = node.retained.get(ev.id, 0) + 1
            if level == ALERT_ONLY:
                times = {max(data, key=lambda r: r.level_m).t_s, data[-1].t_s}
            else:
                layers = build_layers(data, self.cfg)[:2 if level == KEEP_L2 else 1]
                times = {t for layer in layers for t, _ in layer}
            data[:] = [r for r in data if r.t_s in times]
            node.retained[ev.id] = level
            ev.degraded = True
            self.log.append((ev.id, f"level_{level}"))
