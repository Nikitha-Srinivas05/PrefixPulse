"""Sender-side memory of what the server has confirmed. Anything unconfirmed is offered again.

An item is (event_id, layer, version). The version lives here, not on the wire: the ACK lists
sequence numbers of one contact, and each number maps back to the exact version that was sent,
so an ACK for an old version cannot acknowledge a newer one."""
import protocol
from common import ItemState
from config import Config, DEFAULT


class ResumeState:
    def __init__(self, device_id: int, cfg: Config = DEFAULT):
        self.device_id, self.cfg = device_id, cfg
        self.contact = 0
        self.in_flight = {}            # seq -> (kind, event_id, what, key)
        self.slots = {}                # (event_id, layer) -> (content, version)
        self.states = {}               # (event_id, layer, version) -> ItemState
        self.failures = {}             # alert key -> times it provably went out and was not ACKed
        self.crcs = {}                 # seq -> CRC of the frame queued this contact
        self._counted = set()
        self.alerts = {}               # event_id -> signature the server has
        self.points = {}               # event_id -> set of acked point times
        self.background_t_s = -1       # newest reading covered by an acked background
        self.since_background = 0      # contacts since a background was ACKed
        self.degraded = {}             # event_id -> degradation level the server knows

    def register(self, event_id: int, layer: int, content) -> tuple:
        """Key for this content; a changed content gets a new version."""
        old, version = self.slots.get((event_id, layer), (None, 0))
        if content != old:
            # a superseded version can no longer be sent or ACKed: forget it (bounded memory)
            self.states.pop((event_id, layer, version), None)
            self.failures.pop((event_id, layer, version), None)
            version += 1
            self.slots[(event_id, layer)] = (content, version)
        key = (event_id, layer, version)
        self.states.setdefault(key, ItemState.UNSENT)
        return key

    def retries_exhausted(self, key) -> bool:
        return self.failures.get(key, 0) > self.cfg.retry_cap      # 1 send + retry_cap retries

    def new_contact(self):
        self.contact = (self.contact + 1) % 256
        self.since_background += 1
        self.in_flight, self.crcs, self._counted = {}, {}, set()

    def queued(self, seq: int, note: tuple, crc: int = 0) -> None:
        """Queued is NOT transmitted: the sensor cannot know what fitted in the window.
        SENT_UNACKED therefore means "offered and not confirmed"."""
        self.in_flight[seq], self.crcs[seq] = note, crc
        key = note[3]
        if self.states.get(key) != ItemState.ACKED:
            self.states[key] = ItemState.SENT_UNACKED

    def apply_ack(self, ack_bytes: bytes) -> None:
        if not ack_bytes:
            return
        device, contact, seqs = protocol.decode_ack(ack_bytes)
        if (device, contact) != (self.device_id, self.contact):
            return                      # stale or foreign ACK
        tag = 0
        for seq in seqs:
            if seq not in self.in_flight:
                return
            tag ^= self.crcs[seq]
        if tag != protocol.ack_tag(ack_bytes):
            return                      # same contact id, different frames: an old ACK
        for seq in seqs:
            kind, event_id, what, key = self.in_flight[seq]
            self.states[key] = ItemState.ACKED
            if kind == "alert":
                self.alerts[event_id] = what
            elif kind == "curve":
                self.points.setdefault(event_id, set()).update(what)
            elif kind == "degraded":
                self.degraded[event_id] = what
            elif kind == "background":
                self.background_t_s, self.since_background = what, 0
        # Frames go out in order, so an unacked alert BELOW an acked one was certainly sent.
        # Frames with no such evidence (cut off, or every ACK lost) use up no retry.
        for seq, note in self.in_flight.items():
            if note[0] == "alert" and seq not in seqs and seqs and seq < max(seqs) \
                    and seq not in self._counted:
                self._counted.add(seq)
                self.failures[note[3]] = self.failures.get(note[3], 0) + 1

    def reboot(self) -> None:
        """Simulated reboot: confirmations are lost, so everything is offered again.
        The contact counter is kept so an old ACK cannot match a new contact."""
        self.in_flight, self.failures, self.alerts, self.points = {}, {}, {}, {}
        self.states = {k: ItemState.UNSENT for k in self.states}
        self.background_t_s = -1
        self.degraded = {}
