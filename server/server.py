"""Decode, dedupe, reconstruct, raise watch/alert, ACK. One Server per sensor run.
Every strategy, baselines included, is received by this same class."""
import pickle
from dataclasses import dataclass
from enum import IntEnum
from typing import Optional

import protocol
from common import PacketType
from config import Config, DEFAULT


@dataclass(frozen=True)
class Evidence:
    arrived_s: int        # when the server learned it
    when_s: int           # time the level was observed at the sensor
    level_m: float
    kind: str             # "reading", "watch" or "confirmed"


class Stage(IntEnum):
    NOTHING = -1          # no alert yet (curve points may still be held)
    ALERT_ONLY = 0        # alert; no complete coarse curve
    COARSE = 1            # alert + complete L1
    PARTIAL_FINE = 2      # alert + L1 + some refinements
    COMPLETE = 3          # everything the sensor had pending as of complete_as_of


@dataclass(frozen=True)
class EventView:
    event_id: int
    stage: Stage
    start_t_s: Optional[int]
    alert: object                  # protocol.Alert or None
    curve: tuple                   # received points only, nothing filled in
    coarse_complete: bool
    coarse_partial: bool           # some L1 points held, L1 not proven complete
    refinement_points: int
    complete_as_of: Optional[int]
    degraded_level: int            # 0 = sensor still holds raw data
    missing: tuple
    bound_m: Optional[float]       # nominal, None when nothing can be claimed


class Server:
    def __init__(self, cfg: Config = DEFAULT):
        self.cfg = cfg
        self.points = {}          # t_s -> level_m, everything received (deduped by time)
        self.event_points = {}    # event_id -> {t_s: (level_m, layer)}
        self.alerts = {}          # event_id -> (Alert, confirmed, arrived_s)
        self.evidence = []
        self.seen = set()         # content identity of every item already processed
        self._evidence_keys = set()
        self.duplicates = 0
        self.rejected = 0
        self._contact = None
        self._seqs = {}           # seq -> frame CRC, accepted this contact
        self._layers = {}         # (event_id, layer) -> seqs accepted this contact
        self._proven = {}         # (event_id, layer) -> send time at which it was complete
        self.deferred = 0         # child frames refused because a parent was missing
        self.complete_t = {}      # event_id -> send time at which everything pending had arrived
        self.newest = {}          # event_id -> newest send time of any event frame
        self.degraded = {}        # event_id -> degradation level announced by the sensor
        self.starts = {}          # event_id -> start times seen in alerts (identity check)
        self._final = {}          # event_id -> (layer, chunk) of the FINAL frame, this contact
        self.stale = 0            # frames older than the current contact

    def _see(self, event_id, arrived, when, level, kind="reading"):
        key = (event_id, when, level, kind)
        if level >= self.cfg.l_warn and key not in self._evidence_keys:
            self._evidence_keys.add(key)
            self.evidence.append(Evidence(arrived, when, level, kind))

    def _decode_body(self, p, t_s):
        """Payload with ages turned into sensor times, so a resend looks identical.
        Assumes t_s is the sensor's send time (true in this simulator)."""
        if p.type == PacketType.ALERT:
            a = protocol.decode_alert(p.payload)
            return (a.status, a.severity, a.peak_level_m, t_s - a.peak_age_s,
                    a.latest_level_m, a.slope_m_per_min, t_s - a.start_age_s)
        if p.type == PacketType.STATUS:
            level, age = protocol.decode_status(p.payload)
            return (level, t_s - age)
        if p.type in (PacketType.CURVE, PacketType.BACKGROUND):
            return tuple((t_s - age, cm) for age, cm in protocol.decode_curve(p.payload))
        if p.type == PacketType.DEGRADATION and len(p.payload) != 1:
            raise protocol.DecodeError("bad degradation length")
        return (p.payload,)

    def _apply(self, p, body, t_s):
        if p.type == PacketType.ALERT:
            status, severity, peak, peak_t = body[:4]
            confirmed = bool(p.flags & protocol.FLAG_CONFIRMED)
            known = self.starts.get(p.event_id)
            if known and body[6] > max(known):
                self._new_occupant(p.event_id, body[6])
            held = self.alerts.get(p.event_id)
            if held is None or t_s >= held[2]:        # an older alert never replaces a newer one
                self.alerts[p.event_id] = (protocol.decode_alert(p.payload), confirmed, t_s)
            self.starts.setdefault(p.event_id, set()).add(body[6])
            self._see(p.event_id, t_s, peak_t, peak, "confirmed" if confirmed else "watch")
        elif p.type == PacketType.STATUS:
            level, when = body
            self.points[when] = level
            self._see(0, t_s, when, level)
        elif p.type in (PacketType.CURVE, PacketType.BACKGROUND):
            for when, cm in body:
                self.points[when] = cm / 100
                if p.event_id:
                    self.event_points.setdefault(p.event_id, {})[when] = (
                        cm / 100, p.layer >> 4)
                self._see(p.event_id, t_s, when, cm / 100)
        elif p.type == PacketType.DEGRADATION:
            self.degraded[p.event_id] = max(self.degraded.get(p.event_id, 0), p.payload[0])

    def _new_occupant(self, event_id, start_t_s):
        """The one-byte id was reused (an event keeps one start time for life). Forget the old
        event's curve and proofs; points already in self.points stay as history."""
        held = self.event_points.get(event_id, {})
        for t in [t for t in held if t < start_t_s - self.cfg.pre_event_s]:
            del held[t]
        for layer in (1, 2):
            self._proven.pop((event_id, layer), None)
        for table in (self.complete_t, self.degraded, self.starts, self.newest):
            table.pop(event_id, None)

    def _ack(self):
        if not self._seqs:
            return None
        tag = 0
        for crc in self._seqs.values():
            tag ^= crc
        return protocol.encode_ack(self._contact[0], self._contact[1], self._seqs, tag)

    def receive(self, frame: bytes, t_s: int) -> Optional[bytes]:
        """Return the cumulative ACK for this contact (None if nothing is accepted yet).
        A repeated item is acknowledged again but not processed again. A child curve frame
        whose coarser layers did not all arrive is neither used nor acknowledged, so the
        sensor offers it again together with the missing parent."""
        try:
            p = protocol.decode(frame)
            body = self._decode_body(p, t_s)
        except protocol.DecodeError:
            self.rejected += 1
            return None
        contact = (p.device_id, p.contact_id, t_s)
        curve = p.type == PacketType.CURVE and p.event_id != 0
        layer, chunk = p.layer >> 4, p.layer & 0xF
        item = (p.device_id, p.type, p.event_id, layer if curve else p.layer,
                0 if curve else p.flags, body)
        if self._contact and t_s < self._contact[2]:
            # Late frame: keep its content if safe, but leave the current contact and ACK alone.
            self.stale += 1
            if item in self.seen:
                self.duplicates += 1
            elif curve and layer >= 2:
                self.deferred += 1              # parents cannot be verified any more
            else:
                self.seen.add(item)
                self._apply(p, body, t_s)
            return None
        if contact != self._contact:
            self._contact, self._seqs, self._layers, self._final = contact, {}, {}, {}
        if curve and layer >= 2:
            have = sum(len(self._layers.get((p.event_id, n), ())) for n in range(1, layer))
            if have < p.flags:
                self.deferred += 1
                return self._ack()
        if item in self.seen:
            self.duplicates += 1
        else:
            self.seen.add(item)
            self._apply(p, body, t_s)
        if curve and layer:
            got = self._layers.setdefault((p.event_id, layer), set())
            got.add(chunk)
            if layer == 1 and len(got) >= p.flags > 0:
                self._proven[(p.event_id, 1)] = t_s
            for n in range(1, layer):             # an accepted child proves its parents
                self._proven[(p.event_id, n)] = t_s
            if p.final:
                self._final[p.event_id] = (layer, chunk)
            final = self._final.get(p.event_id)
            if (final and (p.event_id, 1) in self._proven
                    and set(range(final[1] + 1)) <= self._layers.get((p.event_id, final[0]), set())):
                self.complete_t[p.event_id] = t_s
        if p.final and p.type == PacketType.ALERT and (p.event_id, 1) in self._proven:
            self.complete_t[p.event_id] = t_s
        if p.event_id:
            self.newest[p.event_id] = max(t_s, self.newest.get(p.event_id, t_s))
        if p.seq < protocol.MAX_ACK_SEQS:
            self._seqs[p.seq] = protocol.frame_crc(frame)
        return self._ack()

    def reconstruct(self, event_id: int):
        """(curve, band): sorted (t_s, level_m) and a NOMINAL error bound, or None.
        A bound is given only for a layer proven complete, and only while no held point is
        newer than that proof. L3 is never proven (nothing finer confirms it)."""
        held = self.event_points.get(event_id, {})
        if not held:
            return [], None
        band = None
        for layer, eps in ((1, self.cfg.eps_coarse), (2, self.cfg.eps_mid)):
            if self._proven.get((event_id, layer), -1) >= max(held):
                band = eps
        return sorted((t, v[0]) for t, v in held.items()), band

    def view(self, event_id: int) -> EventView:
        """What the gateway can honestly say about one event."""
        curve, bound = self.reconstruct(event_id)
        held = self.event_points.get(event_id, {})
        alert = self.alerts.get(event_id)
        coarse = (event_id, 1) in self._proven
        fine = sum(layer >= 2 for _, layer in held.values())
        done = self.complete_t.get(event_id)
        degraded = self.degraded.get(event_id, 0)
        # complete only while nothing newer about the event has been heard since
        complete = done is not None and done >= self.newest.get(event_id, done) and not degraded
        if alert is None:
            stage = Stage.NOTHING
        elif complete:
            stage = Stage.COMPLETE
        elif coarse:
            stage = Stage.PARTIAL_FINE if fine else Stage.COARSE
        else:
            stage = Stage.ALERT_ONLY
        missing = []
        if alert is None:
            missing.append("alert")
        if not coarse:
            missing.append("coarse")
        if not complete:
            missing.append("refinements_dropped_at_sensor" if degraded else "refinements_pending")
        return EventView(event_id, stage, min(self.starts[event_id]) if alert else None,
                         alert[0] if alert else None, tuple(curve), coarse,
                         bool(held) and not coarse, fine, done, degraded, tuple(missing),
                         self.cfg.eps_fine if complete else bound)

    def snapshot(self) -> bytes:
        """Full gateway state for a restart. Load only snapshots this gateway wrote (pickle)."""
        return pickle.dumps(self.__dict__)

    @classmethod
    def restore(cls, data: bytes) -> "Server":
        server = cls.__new__(cls)
        server.__dict__.update(pickle.loads(data))
        return server
