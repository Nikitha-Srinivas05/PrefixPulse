import pytest
import protocol
from common import EventStatus


def test_alert_roundtrip_with_age_over_uint16():
    a = protocol.Alert(EventStatus.EARLY, 0.3, 4.12, 70000, 3.9, -0.07, 259200)
    payload = protocol.encode_alert(a)
    assert len(payload) == 15
    assert protocol.decode_alert(payload) == a


def test_curve_roundtrip_old_points():
    pts = [(259200, 210), (259140, 215), (250000, 400)]
    assert protocol.decode_curve(protocol.encode_curve(pts)) == pts


def test_curve_splits_on_count_and_span():
    pts = [(200000, 1), (100000, 2)] + [(1000 - i, i) for i in range(10)]
    chunks = protocol.split_curve(pts)
    assert sum(chunks, []) == pts
    for c in chunks:
        protocol.encode_curve(c)


def test_bad_inputs():
    with pytest.raises(ValueError):
        protocol.encode_curve([(100000, 1), (0, 2)])
    with pytest.raises(protocol.DecodeError):
        protocol.decode_curve(b"\x00" * 5)
