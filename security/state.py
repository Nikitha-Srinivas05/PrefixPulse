"""Crash-safe, tamper-evident checkpoints. path=None keeps everything in memory (simulations).

File = HMAC-SHA256 (32 B) + pickle. The HMAC is checked BEFORE unpickling, so an edited file is
refused and never executed. The file holds keys in the clear: protect it like the key file."""
import hashlib
import hmac
import os
import pickle


class StateError(Exception):
    pass


class Store:
    def __init__(self, path, initial: dict, create: bool = False, storage_key: bytes = None):
        """create=True is for first-time provisioning only. A missing or damaged file is an
        error otherwise: silently starting again would reuse nonces and allow replays."""
        self.path, self.key, self.data = path, storage_key, initial
        if path is None:
            return
        if not storage_key or len(storage_key) < 16:
            raise StateError("a storage key of at least 16 bytes is needed to save state")
        if create:
            if os.path.exists(path):
                raise StateError(f"{path} already exists; refusing to reset it")
            self.save()
            return
        try:
            with open(path, "rb") as f:
                raw = f.read()
        except OSError as e:
            raise StateError(f"cannot load {path}: provision again with a new key") from e
        tag, body = raw[:32], raw[32:]
        if not hmac.compare_digest(tag, self._mac(body)):
            raise StateError(f"{path} is damaged, altered or saved with another storage key")
        self.data = pickle.loads(body)

    def _mac(self, body: bytes) -> bytes:
        return hmac.new(self.key, body, hashlib.sha256).digest()

    def save(self) -> None:
        if self.path is None:
            return
        body = pickle.dumps(self.data)
        tmp = self.path + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(self._mac(body) + body)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.path)          # atomic: old checkpoint or new one, never half
