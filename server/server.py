"""Decode, dedupe, reconstruct, raise watch/alert, ACK. One Server per sensor run.
Every strategy, baselines included, is received by this same class."""
from dataclasses import dataclass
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
        self._seqs = set()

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
        return (p.payload,)

    def _apply(self, p, body, t_s):
        if p.type == PacketType.ALERT:
            status, severity, peak, peak_t = body[:4]
            confirmed = bool(p.flags & protocol.FLAG_CONFIRMED)
            self.alerts[p.event_id] = (protocol.decode_alert(p.payload), confirmed, t_s)
            self._see(p.event_id, t_s, peak_t, peak, "confirmed" if confirmed else "watch")
        elif p.type == PacketType.STATUS:
            level, when = body
            self.points[when] = level
            self._see(0, t_s, when, level)
        elif p.type in (PacketType.CURVE, PacketType.BACKGROUND):
            for when, cm in body:
                self.points[when] = cm / 100
                if p.event_id:
                    self.event_points.setdefault(p.event_id, {})[when] = (cm / 100, p.layer >> 4)
                self._see(p.event_id, t_s, when, cm / 100)

    def receive(self, frame: bytes, t_s: int) -> Optional[bytes]:
        """Return the cumulative ACK for this contact, or None if the frame was rejected.
        A repeated item is acknowledged again but not processed again."""
        try:
            p = protocol.decode(frame)
            body = self._decode_body(p, t_s)
        except protocol.DecodeError:
            self.rejected += 1
            return None
        item = (p.device_id, p.type, p.event_id, p.layer, p.flags, body)
        if item in self.seen:
            self.duplicates += 1
        else:
            self.seen.add(item)
            self._apply(p, body, t_s)
        if (p.device_id, p.contact_id) != self._contact:
            self._contact, self._seqs = (p.device_id, p.contact_id), set()
        if p.seq < protocol.MAX_ACK_SEQS:
            self._seqs.add(p.seq)
        return protocol.encode_ack(p.device_id, p.contact_id, self._seqs)

    def reconstruct(self, event_id: int):
        """(curve, band): sorted (t_s, level_m) and the error bound of the best layer held.
        The bound is nominal: it applies only once that whole layer has arrived."""
        held = self.event_points.get(event_id, {})
        if not held:
            return [], None
        best = max(layer for _, layer in held.values())
        band = (self.cfg.eps_coarse, self.cfg.eps_mid, self.cfg.eps_fine)[best - 1]
        return sorted((t, v[0]) for t, v in held.items()), band
