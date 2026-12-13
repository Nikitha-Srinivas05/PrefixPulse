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
        self.attempts = {}             # alert key -> contacts in which it was queued, not ACKed
        self.alerts = {}               # event_id -> signature the server has
        self.points = {}               # event_id -> set of acked point times
        self.background_t_s = -1       # newest reading covered by an acked background
        self.since_background = 0      # contacts since a background was ACKed

    def register(self, event_id: int, layer: int, content) -> tuple:
        """Key for this content; a changed content gets a new version."""
        old, version = self.slots.get((event_id, layer), (None, 0))
        if content != old:
            version += 1
            self.slots[(event_id, layer)] = (content, version)
        key = (event_id, layer, version)
        self.states.setdefault(key, ItemState.UNSENT)
        return key

    def retries_exhausted(self, key) -> bool:
        return self.attempts.get(key, 0) > self.cfg.retry_cap      # 1 send + retry_cap retries

    def new_contact(self):
        self.contact = (self.contact + 1) % 256
        self.since_background += 1
        self.in_flight = {}

    def queued(self, seq: int, note: tuple) -> None:
        """The sender cannot know what fits, so queued and unconfirmed is SENT_UNACKED."""
        self.in_flight[seq] = note
        kind, key = note[0], note[3]
        if self.states.get(key) != ItemState.ACKED:
            self.states[key] = ItemState.SENT_UNACKED
        if kind == "alert":
            self.attempts[key] = self.attempts.get(key, 0) + 1

    def apply_ack(self, ack_bytes: bytes) -> None:
        if not ack_bytes:
            return
        device, contact, seqs = protocol.decode_ack(ack_bytes)
        if (device, contact) != (self.device_id, self.contact):
            return                      # stale or foreign ACK
        for seq in seqs:
            if seq not in self.in_flight:
                continue
            kind, event_id, what, key = self.in_flight[seq]
            self.states[key] = ItemState.ACKED
            if kind == "alert":
                self.alerts[event_id] = what
            elif kind == "curve":
                self.points.setdefault(event_id, set()).update(what)
            elif kind == "background":
                self.background_t_s, self.since_background = what, 0

    def reboot(self) -> None:
        """Simulated reboot: confirmations are lost, so everything is offered again.
        The contact counter is kept so an old ACK cannot match a new contact."""
        self.in_flight, self.attempts, self.alerts, self.points = {}, {}, {}, {}
        self.states = {k: ItemState.UNSENT for k in self.states}
        self.background_t_s = -1
