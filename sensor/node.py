"""Our sensor: detector -> event store -> builder -> scheduler -> framer -> resume.
Same interface as the baselines, so the runner treats every strategy identically."""
from collections import deque
from dataclasses import dataclass

import protocol
from common import EventStatus, Packet, PacketType
from config import Config, DEFAULT
from sensor.builder import build_background, build_layers
from sensor.detector import EventDetector
from sensor.resume import ResumeState
from sensor.scheduler import fairness_due, plan_contact_fixed

PRE_EVENT_S = 600      # history kept from before a watch opened


@dataclass
class Spec:
    """A frame before it has a sequence number."""
    type: PacketType
    event_id: int
    layer: int
    payload: bytes
    note: tuple          # (kind, event_id, what) applied if ACKed
    flags: int = 0


class OurStrategy:
    name = "ours_fixed"

    def __init__(self, cfg: Config = DEFAULT, device_id: int = 1):
        self.cfg, self.device_id = cfg, device_id
        self.detector = EventDetector(cfg)
        self.recent = deque(maxlen=cfg.buffer_capacity)
        self.events = {}                       # id -> (Event, readings) : protected evidence
        self.resume = ResumeState(device_id)

    # --- sensing ------------------------------------------------------------------
    def on_reading(self, reading) -> None:
        self.recent.append(reading)
        open_before = self.detector.current
        changed = self.detector.update(reading)
        event = self.detector.current or open_before or (changed[0] if changed else None)
        if event is None:
            return
        stored = self.events.get(event.id)
        if stored is None or stored[0] is not event:       # new event (ids wrap at 255)
            self.resume.alerts.pop(event.id, None)
            self.resume.points.pop(event.id, None)
            history = [r for r in self.recent if r.t_s >= event.start_t_s - PRE_EVENT_S]
            self.events[event.id] = (event, history)
            self._cap_events()
        else:
            stored[1].append(reading)

    def _cap_events(self):
        while len(self.events) > self.cfg.e_max:           # Phase 4 replaces this with the ladder
            victim = min(self.events.values(), key=lambda v: (v[0].severity, v[0].start_t_s))
            del self.events[victim[0].id]

    # --- sending ------------------------------------------------------------------
    def _signature(self, ev):
        return (ev.confirmed_t_s is not None, ev.status == EventStatus.CLOSED,
                round(ev.peak_level_m / self.cfg.version_step_m))

    def _curve_specs(self, ev, layer, points, now_s):
        done = self.resume.points.get(ev.id, set())
        pending = [(now_s - t, cm, t) for t, cm in points if t not in done]
        specs = []
        for n, chunk in enumerate(protocol.split_curve(pending)):
            times = tuple(t for _, _, t in chunk)
            payload = protocol.encode_curve([(age, cm) for age, cm, _ in chunk])
            specs.append(Spec(PacketType.CURVE, ev.id, layer << 4 | min(n, 15), payload,
                              ("curve", ev.id, times)))
        return specs

    def _specs(self, now_s):
        cfg = self.cfg
        order = sorted(self.events.values(), key=lambda v: (-v[0].severity, -v[0].start_t_s))
        alerts, layers = [], [[], [], []]
        for ev, readings in order:
            if self.resume.alerts.get(ev.id) != self._signature(ev):
                body = protocol.encode_alert(protocol.Alert(
                    ev.status, ev.severity, ev.peak_level_m, now_s - ev.peak_t_s,
                    readings[-1].level_m, ev.slope_m_per_min, now_s - ev.start_t_s))
                flags = protocol.FLAG_CONFIRMED if ev.confirmed_t_s is not None else 0
                alerts.append(Spec(PacketType.ALERT, ev.id, 0, body,
                                   ("alert", ev.id, self._signature(ev)), flags))
            for i, points in enumerate(build_layers(readings, cfg)):
                layers[i] += self._curve_specs(ev, i + 1, points, now_s)

        if not alerts and self.recent:
            last = self.recent[-1]
            alerts = [Spec(PacketType.STATUS, 0, 0,
                           protocol.encode_status(last.level_m, now_s - last.t_s),
                           ("status", 0, None))]

        background = []
        quiet = [r for r in self.recent if r.t_s > self.resume.background_t_s
                 and r.t_s > now_s - cfg.background_span_s]
        if quiet:
            points = build_background(quiet, cfg)
            payload = protocol.encode_curve([(now_s - t, cm) for t, cm in points])
            background = [Spec(PacketType.BACKGROUND, 0, 0, payload,
                               ("background", 0, quiet[-1].t_s))]
        return alerts, layers[0], layers[1] + layers[2], background

    def plan_contact(self, budget_bytes: int, now_s: int) -> list:
        self.resume.new_contact()
        queue = plan_contact_fixed(budget_bytes, *self._specs(now_s),
                                   fairness_due(self.resume.since_background, self.cfg), self.cfg)
        frames = []
        for seq, spec in enumerate(queue[:256]):
            frames.append(protocol.encode(Packet(
                spec.type, self.device_id, self.resume.contact, seq,
                spec.event_id, spec.layer, spec.payload, spec.flags)))
            self.resume.in_flight[seq] = spec.note
        return frames

    def on_ack(self, ack_bytes) -> None:
        self.resume.apply_ack(ack_bytes)
