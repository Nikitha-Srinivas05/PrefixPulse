"""Secure, restartable versions of the sensor and gateway: wrappers over the existing classes.

Restart: each side saves its whole state (delivery progress, counters, keys) BEFORE anything
that depends on it leaves the device. A crash in between only causes a resend.
Key rotation: install a new random key on both sides out of band (e.g. a maintenance visit):
gateway.stage_key(device, new) then sensor.install_key(new). The gateway keeps the old key only
until the first valid frame under the new one. Counters are never reset."""
from security import crypto, replay
from security.crypto import SecurityError
from security.state import Store
from server.server import Server

MAX_LOG = 1000


class SecureSensor:
    def __init__(self, node, key: bytes, state_path=None, create=False, storage_key=None):
        """When loading an existing state file, `node` and `key` are replaced by the saved ones."""
        initial = {"node": node, "key": key, "counter": 0, "ack_top": 0}
        self.store = Store(state_path, initial, create, storage_key)
        self.node = self.store.data["node"]
        self._use(self.store.data["key"])
        self.rejected = []

    def _use(self, key):
        self.up, self.down = crypto.cipher(key, crypto.UP), crypto.cipher(key, crypto.DOWN)

    @property
    def counter(self) -> int:
        return self.store.data["counter"]

    def install_key(self, key: bytes) -> None:
        self.store.data["key"] = key
        self.store.save()
        self._use(key)

    def on_reading(self, reading) -> None:
        self.node.on_reading(reading)
        self.store.save()

    def plan_contact(self, budget_bytes: int, now_s: int) -> list:
        out = []
        for frame in self.node.plan_contact(budget_bytes, now_s):
            self.store.data["counter"] += 1
            out.append(crypto.seal_frame(self.up, frame, self.counter))
        self.store.save()                   # saved before any frame can be sent
        return out

    def on_ack(self, data: bytes) -> bool:
        try:
            counter, ack = crypto.open_ack(self.down, data)
            if counter <= self.store.data["ack_top"]:
                raise SecurityError("replayed ACK")
        except SecurityError as e:
            self.rejected.append(e.reason)
            return False
        self.node.on_ack(ack)
        self.store.data["ack_top"] = counter
        self.store.save()
        return True


class SecureGateway:
    """One Server per device, so two sensors' event 1 can never mix."""

    def __init__(self, server, keys: dict, state_path=None, create=False, storage_key=None):
        """server: a Server (single device) or {device id: Server}."""
        servers = server if isinstance(server, dict) else {d: server for d in keys}
        if len({id(s) for s in servers.values()}) != len(keys) or set(servers) != set(keys):
            raise ValueError("each device needs its own Server")
        initial = {"devices": {d: {"key": k, "pending": None, "top": 0, "seen": 0, "down": 0}
                               for d, k in keys.items()},
                   "servers": servers, "events": []}
        self.store = Store(state_path, initial, create, storage_key)
        self.servers = self.store.data["servers"]
        self.events = self.store.data["events"]     # (t_s, claimed device id, reason)
        self._ciphers = {}

    @property
    def server(self) -> Server:
        """The only server, for single-device use."""
        (only,) = self.servers.values()
        return only

    def _pair(self, key):
        if key not in self._ciphers:
            self._ciphers[key] = (crypto.cipher(key, crypto.UP), crypto.cipher(key, crypto.DOWN))
        return self._ciphers[key]

    def stage_key(self, device: int, key: bytes) -> None:
        self.store.data["devices"][device]["pending"] = key
        self.store.save()

    def _log(self, t_s, device, reason):
        self.events.append((t_s, device, reason))
        del self.events[:-MAX_LOG]

    def _open(self, state, data):
        """(key that verified, counter, inner frame)."""
        failure = None
        for key in (state["key"], state["pending"]):
            if key is None:
                continue
            try:
                return (key, *crypto.open_frame(self._pair(key)[0], data))
            except SecurityError as e:
                failure = e
        raise failure

    def receive(self, data: bytes, t_s: int):
        """Sealed ACK, or None. Nothing reaches a server unless it verifies and is new."""
        device = data[1] if len(data) > 1 else None
        try:
            state = self.store.data["devices"].get(device)
            if state is None:
                raise SecurityError("unknown device")
            key, counter, frame = self._open(state, data)
            if not replay.check_and_mark(state, counter):
                raise SecurityError("replay")
        except SecurityError as e:
            self._log(t_s, device, e.reason)        # no disk write for junk
            return None
        if key == state["pending"]:                 # rotation confirmed: retire the old key
            state["key"], state["pending"] = key, None
            self._log(t_s, device, "new key in use")
        ack = self.servers[device].receive(frame, t_s)
        if ack is not None:
            state["down"] += 1
        self.store.save()                           # saved before the ACK can leave
        return None if ack is None else crypto.seal_ack(self._pair(key)[1], ack, state["down"])
