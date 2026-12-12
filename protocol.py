"""Wire format. Header (6 B) + payload (<=42 B) + CRC16 (2 B), max frame 50 B.
Header: [type:4|flags:4][device][contact][seq][event][layer]. Times inside payloads are
ages: SECONDS before transmit time (uint32); levels are uint16 centimetres."""
import struct
from common import Packet, PacketType
from config import DEFAULT

HEADER_FMT = "!BBBBBB"
# Payload layouts (frozen). uint16 seconds only reaches 18.2 h, so ages are uint32.
ALERT_FMT = "!BBHIHbI"      # status, severity*100, peak cm, peak age s, latest cm,
                            # slope cm/min (signed), start age s  = 15 B
CURVE_BASE_FMT = "!I"       # age in seconds of the OLDEST point in this packet
CURVE_POINT_FMT = "!HH"     # seconds after the oldest point, level cm
MAX_OFFSET_S = 0xFFFF       # a longer span must start a new packet
MAX_FRAME = DEFAULT.max_frame_bytes
OVERHEAD = DEFAULT.overhead_bytes


class DecodeError(Exception):
    pass


def crc16_ccitt(data: bytes, init: int = 0xFFFF) -> int:
    crc = init
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def encode(p: Packet) -> bytes:
    if not 0 <= p.flags <= 0xF:
        raise ValueError("flags must fit in 4 bits")
    head = struct.pack(HEADER_FMT, (int(p.type) << 4) | p.flags,
                       p.device_id, p.contact_id, p.seq, p.event_id, p.layer)
    body = head + p.payload
    frame = body + struct.pack("!H", crc16_ccitt(body))
    if len(frame) > MAX_FRAME:
        raise ValueError(f"frame {len(frame)} B exceeds {MAX_FRAME} B")
    return frame


def decode(frame: bytes) -> Packet:
    if len(frame) < OVERHEAD:
        raise DecodeError("too short")
    body, crc = frame[:-2], struct.unpack("!H", frame[-2:])[0]
    if crc16_ccitt(body) != crc:
        raise DecodeError("bad crc")
    tf, dev, con, seq, ev, lay = struct.unpack(HEADER_FMT, body[:6])
    try:
        ptype = PacketType(tf >> 4)
    except ValueError as e:
        raise DecodeError("bad type") from e
    return Packet(ptype, dev, con, seq, ev, lay, body[6:], tf & 0xF)


# --- Phase 1 (Member 2): payload codecs ---------------------------------------------
def encode_alert(*args, **kwargs) -> bytes:
    """Pack ALERT_FMT. Ages are in seconds."""
    raise NotImplementedError


def decode_alert(payload: bytes):
    raise NotImplementedError


def encode_curve(points) -> bytes:
    """points: list of (age_s, level_cm), oldest first, at most 8.
    Wire: CURVE_BASE_FMT + one CURVE_POINT_FMT per point (offset = base_age - age_s)."""
    raise NotImplementedError


def decode_curve(payload: bytes):
    raise NotImplementedError
