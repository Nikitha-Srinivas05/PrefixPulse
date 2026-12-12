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
        self.rejected = 0
        self._contact = None
        self._seqs = set()

    def _see(self, arrived, when, level, kind="reading"):
        if level >= self.cfg.l_warn:
            self.evidence.append(Evidence(arrived, when, level, kind))

    def receive(self, frame: bytes, t_s: int) -> Optional[bytes]:
        """Return the cumulative ACK for this contact, or None if the frame was rejected."""
        try:
            p = protocol.decode(frame)
            if p.type == PacketType.ALERT:
                a = protocol.decode_alert(p.payload)
                confirmed = bool(p.flags & protocol.FLAG_CONFIRMED)
                self.alerts[p.event_id] = (a, confirmed, t_s)
                self._see(t_s, t_s - a.peak_age_s, a.peak_level_m,
                          "confirmed" if confirmed else "watch")
            elif p.type == PacketType.STATUS:
                level, age = protocol.decode_status(p.payload)
                self.points[t_s - age] = level
                self._see(t_s, t_s - age, level)
            elif p.type in (PacketType.CURVE, PacketType.BACKGROUND):
                for age, cm in protocol.decode_curve(p.payload):
                    self.points[t_s - age] = cm / 100
                    if p.event_id:
                        self.event_points.setdefault(p.event_id, {})[t_s - age] = (
                            cm / 100, p.layer >> 4)
                    self._see(t_s, t_s - age, cm / 100)
        except protocol.DecodeError:
            self.rejected += 1
            return None
        if (p.device_id, p.contact_id) != self._contact:
            self._contact, self._seqs = (p.device_id, p.contact_id), set()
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
