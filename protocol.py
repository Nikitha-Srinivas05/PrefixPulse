"""Wire format. Header (6 B) + payload (<=42 B) + CRC16 (2 B), max frame 50 B.
Header: [type:4|flags:4][device][contact][seq][event][layer]. Times inside payloads are
ages: SECONDS before transmit time (uint32); levels are uint16 centimetres."""
import struct
from dataclasses import dataclass
from common import EventStatus, Packet, PacketType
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


# CURVE and ALERT layer byte on the wire: [final:1][layer:3][chunk:4]. FINAL marks the last pending frame of an
# event's whole representation (on an ALERT: no curve point is pending at all). It uses a previously unused bit, so frame sizes are unchanged.
# decode() strips it into Packet.final, so Packet.layer keeps its original meaning.
FINAL_BIT = 0x80
DEGRADED_FMT = "!B"          # DEGRADATION payload: level kept (1 = up to L2, 2 = L1, 3 = alert only)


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
                       p.device_id, p.contact_id, p.seq, p.event_id,
                       p.layer | (FINAL_BIT if p.final else 0))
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
    final = ptype in (PacketType.CURVE, PacketType.ALERT) and bool(lay & FINAL_BIT)
    return Packet(ptype, dev, con, seq, ev, lay & ~FINAL_BIT if final else lay, body[6:],
                  tf & 0xF, final)


# --- payload codecs ---------------------------------------------------------------
STATUS_CODE = {EventStatus.EARLY: 1, EventStatus.CONFIRMED: 2,
               EventStatus.ACTIVE: 3, EventStatus.CLOSED: 4}
CODE_STATUS = {v: k for k, v in STATUS_CODE.items()}


@dataclass(frozen=True)
class Alert:
    status: EventStatus
    severity: float
    peak_level_m: float
    peak_age_s: int
    latest_level_m: float
    slope_m_per_min: float
    start_age_s: int


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def _cm(level_m: float) -> int:
    return _clamp(round(level_m * 100), 0, 0xFFFF)


def wire_level(level_m: float) -> float:
    """The level the receiver will reconstruct for this reading (centimetre steps)."""
    return _cm(level_m) / 100


def encode_alert(a: Alert) -> bytes:
    """Pack ALERT_FMT. Ages are in seconds. Out-of-range levels and slopes are clamped."""
    return struct.pack(ALERT_FMT, STATUS_CODE[a.status], _clamp(round(a.severity * 100), 0, 100),
                       _cm(a.peak_level_m), a.peak_age_s, _cm(a.latest_level_m),
                       _clamp(round(a.slope_m_per_min * 100), -128, 127), a.start_age_s)


def decode_alert(payload: bytes) -> Alert:
    if len(payload) != struct.calcsize(ALERT_FMT):
        raise DecodeError("bad alert length")
    st, sev, peak, peak_age, latest, slope, start_age = struct.unpack(ALERT_FMT, payload)
    if st not in CODE_STATUS:
        raise DecodeError("bad status")
    return Alert(CODE_STATUS[st], sev / 100, peak / 100, peak_age, latest / 100,
                 slope / 100, start_age)


def encode_curve(points) -> bytes:
    """points: list of (age_s, level_cm), oldest first, at most 8."""
    if not 1 <= len(points) <= DEFAULT.max_points_per_packet:
        raise ValueError("1 to 8 points per packet")
    base = points[0][0]
    out = struct.pack(CURVE_BASE_FMT, base)
    for age_s, level_cm in points:
        offset = base - age_s
        if not 0 <= offset <= MAX_OFFSET_S:
            raise ValueError("points must be oldest first and within 65535 s")
        out += struct.pack(CURVE_POINT_FMT, offset, level_cm)
    return out


def decode_curve(payload: bytes):
    head, step = struct.calcsize(CURVE_BASE_FMT), struct.calcsize(CURVE_POINT_FMT)
    if len(payload) < head + step or (len(payload) - head) % step:
        raise DecodeError("bad curve length")
    base = struct.unpack(CURVE_BASE_FMT, payload[:head])[0]
    return [(base - off, cm) for off, cm in struct.iter_unpack(CURVE_POINT_FMT, payload[head:])]


def split_curve(points, max_points: int = DEFAULT.max_points_per_packet):
    """Cut oldest-first points into chunks that fit one packet (count and time span)."""
    chunks = []
    for p in points:
        if chunks and len(chunks[-1]) < max_points and chunks[-1][0][0] - p[0] <= MAX_OFFSET_S:
            chunks[-1].append(p)
        else:
            chunks.append([p])
    return chunks


# --- STATUS and ACK ----------------------------------------------------------------
STATUS_FMT = "!HI"           # latest level cm, its age in seconds
FLAG_CONFIRMED = 1           # ALERT header flag: this event passed persistence


def encode_status(level_m: float, age_s: int) -> bytes:
    return struct.pack(STATUS_FMT, _cm(level_m), age_s)


def decode_status(payload: bytes):
    if len(payload) != struct.calcsize(STATUS_FMT):
        raise DecodeError("bad status length")
    cm, age = struct.unpack(STATUS_FMT, payload)
    return cm / 100, age


MAX_ACK_BYTES = 16
MAX_ACK_SEQS = (MAX_ACK_BYTES - 4) * 8      # 96: a sender must not queue more frames than this
MAX_CHUNKS = 15      # curve chunks per event and layer in one contact (dependency count is 4 bits)


def frame_crc(frame: bytes) -> int:
    return struct.unpack("!H", frame[-2:])[0]


def encode_ack(device_id: int, contact_id: int, seqs, tag: int = 0) -> bytes:
    """[device][contact][tag:2][bitmap of received sequence numbers].
    tag = XOR of the CRCs of the acknowledged frames. The 1-byte contact id repeats every 256
    contacts; the tag stops an old ACK from matching different frames sent under a reused id."""
    if max(seqs, default=0) >= MAX_ACK_SEQS:
        raise ValueError("sequence number does not fit in a 16 B ACK")
    bits = bytearray(max(seqs, default=-1) // 8 + 1)
    for s in seqs:
        bits[s // 8] |= 1 << (s % 8)
    return struct.pack("!BBH", device_id, contact_id, tag) + bytes(bits)


def decode_ack(ack: bytes):
    """(device, contact, seqs). The tag is read with ack_tag()."""
    if len(ack) < 4:
        raise DecodeError("short ack")
    seqs = [i * 8 + b for i, byte in enumerate(ack[4:]) for b in range(8) if byte >> b & 1]
    return ack[0], ack[1], seqs


def ack_tag(ack: bytes) -> int:
    return struct.unpack("!H", ack[2:4])[0]
