"""What the server has confirmed. Anything not confirmed is simply offered again."""
import protocol


class ResumeState:
    def __init__(self, device_id: int):
        self.device_id = device_id
        self.contact = 0
        self.in_flight = {}            # seq -> (kind, event_id, what)
        self.alerts = {}               # event_id -> signature the server has
        self.points = {}               # event_id -> set of acked point times
        self.background_t_s = -1       # newest reading covered by an acked background
        self.since_background = 0      # contacts since a background was ACKed

    def new_contact(self):
        self.contact = (self.contact + 1) % 256
        self.since_background += 1
        self.in_flight = {}

    def apply_ack(self, ack_bytes: bytes) -> None:
        if not ack_bytes:
            return
        device, contact, seqs = protocol.decode_ack(ack_bytes)
        if (device, contact) != (self.device_id, self.contact):
            return                      # stale or foreign ACK
        for seq in seqs:
            kind, event_id, what = self.in_flight.get(seq, (None, None, None))
            if kind == "alert":
                self.alerts[event_id] = what
            elif kind == "curve":
                self.points.setdefault(event_id, set()).update(what)
            elif kind == "background":
                self.background_t_s, self.since_background = what, 0
