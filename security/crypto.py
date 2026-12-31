"""Secure envelope around PrefixPulse frames. AES-128-CCM with an 8 B tag, one key per direction.

Uplink:   [header:6][counter:4][encrypted payload][tag:8]   header readable but authenticated
Downlink: [device:1][counter:4][encrypted ACK body][tag:8]

The CRC16 of the inner frame is not sent (the tag replaces it); it is recomputed on arrival,
so protocol.py, the sender's ACK matching and the server are unchanged."""
import struct

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESCCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

import protocol
from config import DEFAULT

HEADER, COUNTER, TAG = DEFAULT.header_bytes, 4, 8
MAX_COUNTER = 2 ** 32 - 1
UP, DOWN = 0, 1


class SecurityError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def cipher(master: bytes, direction: int) -> AESCCM:
    info = b"prefixpulse-v1-" + (b"up" if direction == UP else b"down")
    key = HKDF(algorithm=hashes.SHA256(), length=16, salt=None, info=info).derive(master)
    return AESCCM(key, tag_length=TAG)


def _nonce(direction: int, device: int, counter: int) -> bytes:
    return struct.pack("!BBI7x", direction, device, counter)


def _seal(aes, direction, device, counter, clear: bytes, secret: bytes) -> bytes:
    if not 0 < counter <= MAX_COUNTER:
        raise SecurityError("counter exhausted")
    aad = clear + struct.pack("!I", counter)
    return aad + aes.encrypt(_nonce(direction, device, counter), secret, aad)


def _open(aes, direction, device, data: bytes, clear_len: int):
    """(clear part, counter, decrypted part)."""
    start = clear_len + COUNTER
    if len(data) < start + TAG:
        raise SecurityError("too short")
    counter = struct.unpack("!I", data[clear_len:start])[0]
    try:
        secret = aes.decrypt(_nonce(direction, device, counter), data[start:], data[:start])
    except InvalidTag:
        raise SecurityError("authentication failed") from None
    return data[:clear_len], counter, secret


def seal_frame(aes, frame: bytes, counter: int) -> bytes:
    head, payload = frame[:HEADER], frame[HEADER:-2]
    out = _seal(aes, UP, head[1], counter, head, payload)
    if len(out) > DEFAULT.secure_max_frame_bytes:
        raise SecurityError("frame too large")
    return out


def open_frame(aes, data: bytes):
    """(counter, inner frame with its CRC rebuilt)."""
    if len(data) < HEADER or len(data) > DEFAULT.secure_max_frame_bytes:
        raise SecurityError("bad length")
    head, counter, payload = _open(aes, UP, data[1], data, HEADER)
    body = head + payload
    return counter, body + struct.pack("!H", protocol.crc16_ccitt(body))


def seal_ack(aes, ack: bytes, counter: int) -> bytes:
    return _seal(aes, DOWN, ack[0], counter, ack[:1], ack[1:])


def open_ack(aes, data: bytes):
    """(counter, inner ACK)."""
    if not data:
        raise SecurityError("too short")
    device, counter, body = _open(aes, DOWN, data[0], data, 1)
    return counter, device + body
