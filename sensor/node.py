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
from sensor.retention import ALERT_ONLY, RetentionManager
from sensor.scheduler import fairness_due, plan_contact_fixed, plan_contact_greedy

PRE_EVENT_S = DEFAULT.pre_event_s


@dataclass
class Spec:
    """A frame before it has a sequence number."""
    type: PacketType
    event_id: int
    layer: int
    payload: bytes
    note: tuple          # (kind, event_id, what, item key) applied if ACKed
    flags: int = 0
    final: bool = False


class OurStrategy:
    name = "ours_fixed"

    def __init__(self, cfg: Config = DEFAULT, device_id: int = 1):
        self.cfg, self.device_id = cfg, device_id
        self.detector = EventDetector(cfg)
        self.recent = deque(maxlen=cfg.buffer_capacity)
        self.events = {}                       # id -> (Event, readings) : protected evidence
        self.resume = ResumeState(device_id, cfg)
        self.offered = {}                      # event id -> (start, last offered alert snapshot)
        self.deferred_chunks = 0
        self.retention = RetentionManager(cfg)
        self.retained = {}                     # event id -> retention level (absent = raw)
        self.dropped = []                      # (event id, start_t_s, reason): never silent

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
            self.resume.degraded.pop(event.id, None)
            self.retained.pop(event.id, None)
            history = [r for r in self.recent if r.t_s >= event.start_t_s - PRE_EVENT_S]
            self.events[event.id] = (event, history)
            self._cap_events()
        else:
            stored[1].append(reading)
        self.retention.enforce(self)

    def _cap_events(self):
        """Delivered events go first, then lowest severity, then oldest. The open watch/event is
        never the victim; an unconfirmed watch may use one extra slot rather than push out
        undelivered evidence of higher severity."""
        current = self.detector.current
        while len(self.events) > self.cfg.e_max:
            others = [v for v in self.events.values() if v[0] is not current]
            done = [v for v in others if self.retention._delivered(self, *v)]
            victim = min(done or others, key=lambda v: (v[0].severity, v[0].start_t_s))
            if (not done and current is not None and current.status == EventStatus.EARLY
                    and victim[0].severity > current.severity
                    and len(self.events) == self.cfg.e_max + 1):
                break
            del self.events[victim[0].id]
            self.retained.pop(victim[0].id, None)
            self.dropped.append((victim[0].id, victim[0].start_t_s, "event cap"))

    # --- sending ------------------------------------------------------------------
    def _snapshot(self, ev, latest_m):
        """The alert content that matters: (confirmed, closed, peak step, severity,
        latest level, slope)."""
        return (ev.confirmed_t_s is not None, ev.status == EventStatus.CLOSED,
                round(ev.peak_level_m / self.cfg.version_step_m), round(ev.severity * 100),
                protocol.wire_level(latest_m), round(ev.slope_m_per_min, 2))

    def _changed(self, old, new) -> bool:
        """Small moves in latest level or slope are ignored; anything else is a change."""
        return (old is None or old[:4] != new[:4]
                or abs(new[4] - old[4]) >= self.cfg.alert_latest_step_m - 1e-9
                or abs(new[5] - old[5]) >= self.cfg.alert_slope_step - 1e-9)

    def _curve_specs(self, ev, layer, points, now_s, needs):
        """needs: coarser frames of this event pending in this contact. Returns (specs, fits).
        fits is False if this layer has more chunks than one contact can describe."""
        done = self.resume.points.get(ev.id, set())
        pending = [(now_s - t, cm, t) for t, cm in points if t not in done]
        chunks = protocol.split_curve(pending)
        fits = len(chunks) <= protocol.MAX_CHUNKS
        if not fits:
            self.deferred_chunks += len(chunks) - protocol.MAX_CHUNKS
            chunks = chunks[:protocol.MAX_CHUNKS]      # the rest stay pending for later
        flags = (len(chunks) if fits else 0) if layer == 1 else needs   # 0: never provably complete
        specs = []
        for n, chunk in enumerate(chunks):
            times = tuple(t for _, _, t in chunk)
            payload = protocol.encode_curve([(age, cm) for age, cm, _ in chunk])
            slot = layer << 4 | n
            key = self.resume.register(ev.id, slot, (ev.start_t_s, times))
            specs.append(Spec(PacketType.CURVE, ev.id, slot, payload,
                              ("curve", ev.id, times, key), flags))
        return specs, fits

    def _specs(self, now_s):
        cfg = self.cfg
        order = sorted(self.events.values(), key=lambda v: (-v[0].severity, -v[0].start_t_s))
        alerts, spent, layers, notices = [], [], [[], [], []], []
        for ev, readings in order:
            latest = readings[-1].level_m
            alert_spec = None
            snap = self._snapshot(ev, latest)
            if self._changed(self.resume.alerts.get(ev.id), snap):
                body = protocol.encode_alert(protocol.Alert(
                    ev.status, ev.severity, ev.peak_level_m, now_s - ev.peak_t_s,
                    latest, ev.slope_m_per_min, now_s - ev.start_t_s))
                flags = protocol.FLAG_CONFIRMED if ev.confirmed_t_s is not None else 0
                offered = self.offered.get(ev.id)
                if offered is None or offered[0] != ev.start_t_s or self._changed(offered[1], snap):
                    offered = self.offered[ev.id] = (ev.start_t_s, snap)
                key = self.resume.register(ev.id, 0, offered)
                spec = Spec(PacketType.ALERT, ev.id, 0, body, ("alert", ev.id, snap, key), flags)
                # past the retry cap: behind the other alerts, still ahead of every curve
                (spent if self.resume.retries_exhausted(key) else alerts).append(spec)
                alert_spec = spec
            level = self.retained.get(ev.id, 0)
            if level and self.resume.degraded.get(ev.id) != level:
                key = self.resume.register(ev.id, 255, (ev.start_t_s, level))
                notices.append(Spec(PacketType.DEGRADATION, ev.id, 0, bytes([level]),
                                    ("degraded", ev.id, level, key)))
            if level >= ALERT_ONLY:
                continue
            needs, complete, event_specs = 0, True, []
            for i, points in enumerate(build_layers(readings, cfg)):
                # a child is queued only if every coarser frame can be named in its 4-bit count
                if not complete or needs > protocol.MAX_CHUNKS:
                    break
                specs, complete = self._curve_specs(ev, i + 1, points, now_s, needs)
                layers[i] += specs
                event_specs += specs
                needs += len(specs)
            if event_specs and complete and not level:       # degraded data is never "complete"
                event_specs[-1].final = True
            elif not event_specs and complete and not level and alert_spec:
                alert_spec.final = True       # everything else is ACKed: say so on the alert

        alerts += spent
        status = []
        if not alerts and self.recent:
            last = self.recent[-1]
            status = [Spec(PacketType.STATUS, 0, 0,
                           protocol.encode_status(last.level_m, now_s - last.t_s),
                           ("status", 0, None, self.resume.register(0, 0, last.t_s)))]
            # a heartbeat is routine data: it must not push L1 or refinements out of a window
            if not (cfg.status_yields and any(layers)):
                alerts, status = status, []

        background = []
        quiet = [r for r in self.recent if r.t_s > self.resume.background_t_s
                 and r.t_s > now_s - cfg.background_span_s]
        if quiet:
            points = build_background(quiet, cfg)
            payload = protocol.encode_curve([(now_s - t, cm) for t, cm in points])
            background = [Spec(PacketType.BACKGROUND, 0, 0, payload,
                               ("background", 0, quiet[-1].t_s,
                                self.resume.register(0, 1, quiet[-1].t_s)))]
        return alerts, layers[0] + notices, layers[1] + layers[2], background + status

    def _order(self, budget_bytes, specs, due):
        return plan_contact_fixed(budget_bytes, *specs, due, self.cfg)

    def plan_contact(self, budget_bytes: int, now_s: int) -> list:
        self.resume.new_contact()
        queue = self._order(budget_bytes, self._specs(now_s),
                            fairness_due(self.resume.since_background, self.cfg))
        frames = []
        for seq, spec in enumerate(queue[:protocol.MAX_ACK_SEQS]):
            frames.append(protocol.encode(Packet(
                spec.type, self.device_id, self.resume.contact, seq,
                spec.event_id, spec.layer, spec.payload, spec.flags, spec.final)))
            self.resume.queued(seq, spec.note, protocol.frame_crc(frames[-1]))
        return frames

    def reboot(self) -> None:
        self.resume.reboot()

    def on_ack(self, ack_bytes) -> None:
        self.resume.apply_ack(ack_bytes)


class AdaptiveStrategy(OurStrategy):
    """Same sensor, but L2/L3 frames are ordered by distortion reduction per byte."""
    name = "ours_adaptive"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.rdo_fallbacks = 0

    def _count_fallback(self):
        self.rdo_fallbacks += 1

    def _order(self, budget_bytes, specs, due):
        alerts, coarse, fine, background = specs
        readings = {ev_id: data for ev_id, (_, data) in self.events.items()}
        known = {}                                  # ACKed points, then L1 queued ahead
        for ev_id in {s.event_id for s in fine}:
            times = set(self.resume.points.get(ev_id, ()))
            times |= {t for s in coarse if s.event_id == ev_id and s.type == PacketType.CURVE for t in s.note[2]}
            known[ev_id] = {r.t_s: r.level_m for r in readings[ev_id] if r.t_s in times}
        return plan_contact_greedy(budget_bytes, alerts, coarse, fine, background, due,
                                   readings, known, self.cfg, self._count_fallback)
