"""Shared data model. Frozen in Phase 0: do not change without telling your teammate."""
from dataclasses import dataclass, field
from enum import Enum, IntEnum
from typing import Optional, Tuple


@dataclass(frozen=True)
class Reading:
    t_s: int            # seconds since simulation start
    level_m: float


class EventStatus(Enum):
    EARLY = "early"
    CONFIRMED = "confirmed"
    ACTIVE = "active"
    CLOSED = "closed"


@dataclass
class Event:
    id: int
    status: EventStatus
    start_t_s: int
    peak_t_s: int
    peak_level_m: float
    slope_m_per_min: float
    severity: float
    version: int = 1
    degraded: bool = False
    end_t_s: Optional[int] = None
    confirmed_t_s: Optional[int] = None    # None means it stayed an early watch


class PacketType(IntEnum):
    ALERT = 1
    STATUS = 2
    CURVE = 3
    BACKGROUND = 4
    DEGRADATION = 5


class ItemState(Enum):
    UNSENT = "unsent"
    SENT_UNACKED = "sent_unacked"
    ACKED = "acked"


ItemKey = Tuple[int, int, int]   # (event_id, layer, version)


@dataclass
class Item:
    key: ItemKey
    type: PacketType
    size_bytes: int                # payload bytes only
    parent: Optional[ItemKey] = None
    payload: bytes = b""
    value: float = 0.0
    state: ItemState = ItemState.UNSENT
    retries: int = 0


@dataclass(frozen=True)
class Packet:
    type: PacketType
    device_id: int
    contact_id: int
    seq: int
    event_id: int
    layer: int
    payload: bytes = b""
    flags: int = 0                 # 4 bits
    final: bool = False            # CURVE: last pending frame; ALERT: no curve points pending
