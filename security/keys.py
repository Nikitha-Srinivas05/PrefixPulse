"""One 128-bit key per device. The key file is secret: keep it out of git.
In this simulation keys sit in a plain file; real hardware would need protected storage."""
import json
import os
import secrets


def new_key() -> bytes:
    return secrets.token_bytes(16)


def save_keys(path: str, keys: dict) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({str(d): k.hex() for d, k in keys.items()}, f)


def load_keys(path: str) -> dict:
    with open(path) as f:
        return {int(d): bytes.fromhex(k) for d, k in json.load(f).items()}
