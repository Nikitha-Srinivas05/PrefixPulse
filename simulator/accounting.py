"""Byte accounting. Sent, received and acknowledged are different things.
deferred  = received but refused (parent missing); not acknowledged
sent      = whole frames the channel carried (lost ones included)
received  = frames that reached the server; "new" excludes ones carrying nothing new
acked     = frames confirmed back to the sensor by a surviving ACK
retx      = sent frames whose whole content had been sent before
Partial frames at a cut-off are airtime (cut_off_bytes), never a delivery."""
import protocol
from common import PacketType


def units(frame: bytes, t_s: int) -> set:
    """What a frame says, with ages turned into times so a resend is recognisable."""
    p = protocol.decode(frame)
    if p.type == PacketType.ALERT:
        a = protocol.decode_alert(p.payload)
        return {(p.type, p.event_id, p.flags, a.status, a.severity, a.peak_level_m,
                 t_s - a.peak_age_s, a.latest_level_m, a.slope_m_per_min, t_s - a.start_age_s)}
    if p.type == PacketType.STATUS:
        level, age = protocol.decode_status(p.payload)
        return {(p.type, t_s - age, level)}
    return {(p.type, t_s - age, cm) for age, cm in protocol.decode_curve(p.payload)}


class Account:
    KEYS = ("alert_bytes", "status_bytes", "curve_bytes", "background_bytes", "ack_bytes",
            "retx_bytes", "cut_off_bytes", "sent_bytes", "received_bytes", "new_received_bytes",
            "acked_bytes", "queued_not_sent", "sent_not_acked", "deferred_bytes", "fine_new_bytes",
            "received_frames", "acked_frames")

    def __init__(self):
        for k in self.KEYS:
            setattr(self, k, 0)
        self._sent, self._received = set(), set()

    @property
    def total_bytes(self):
        """Airtime on the uplink (including cut-off partials) plus ACK downlink."""
        return self.sent_bytes + self.cut_off_bytes + self.ack_bytes

    def contact(self, frames, sent, arrived, used, acked_seqs, t_s, deferred=()):
        for i in sent:
            f, u = frames[i], units(frames[i], t_s)
            kind = PacketType(f[0] >> 4).name.lower() + "_bytes"
            setattr(self, kind, getattr(self, kind) + len(f))
            self.sent_bytes += len(f)
            if u <= self._sent:
                self.retx_bytes += len(f)
            self._sent |= u
        for i in arrived:
            u = units(frames[i], t_s)
            self.received_bytes += len(frames[i])
            self.received_frames += 1
            if i in deferred:              # arrived, but unusable without its parent
                self.deferred_bytes += len(frames[i])
                continue
            if not u <= self._received:
                self.new_received_bytes += len(frames[i])
                p = protocol.decode(frames[i])
                if p.type == PacketType.CURVE and p.event_id and p.layer >> 4 >= 2:
                    self.fine_new_bytes += len(frames[i])
            self._received |= u
        self.cut_off_bytes += used - sum(len(frames[i]) for i in sent)
        acked = [i for i in sent if protocol.decode(frames[i]).seq in acked_seqs]
        self.acked_frames += len(acked)
        self.acked_bytes += sum(len(frames[i]) for i in acked)
        self.queued_not_sent += len(frames) - len(sent)
        self.sent_not_acked += len(sent) - len(acked)
