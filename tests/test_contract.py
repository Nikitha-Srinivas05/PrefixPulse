import dataclasses
import importlib
import struct
import pytest
from common import Packet, PacketType
from config import DEFAULT, Config
import protocol


def test_config_overhead_and_payload():
    assert DEFAULT.overhead_bytes == 8
    assert DEFAULT.max_payload_bytes == 42
    assert DEFAULT.eps_coarse > DEFAULT.eps_mid > DEFAULT.eps_fine
    assert DEFAULT.l_warn < DEFAULT.l_crit


def test_config_is_frozen():
    with pytest.raises(Exception):
        DEFAULT.l_warn = 99.0


def test_packet_roundtrip():
    p = Packet(PacketType.ALERT, 7, 3, 1, 12, 0, bytes(range(11)), flags=2)
    assert protocol.decode(protocol.encode(p)) == p


def test_frame_size_limit():
    ok = Packet(PacketType.CURVE, 1, 1, 1, 1, 1, bytes(DEFAULT.max_payload_bytes))
    assert len(protocol.encode(ok)) == DEFAULT.max_frame_bytes
    too_big = Packet(PacketType.CURVE, 1, 1, 1, 1, 1, bytes(DEFAULT.max_payload_bytes + 1))
    with pytest.raises(ValueError):
        protocol.encode(too_big)


def test_corruption_is_detected():
    frame = bytearray(protocol.encode(Packet(PacketType.STATUS, 1, 1, 1, 0, 0, b"abc")))
    frame[7] ^= 0x01
    with pytest.raises(protocol.DecodeError):
        protocol.decode(bytes(frame))


def test_truncated_frame_is_rejected():
    frame = protocol.encode(Packet(PacketType.STATUS, 1, 1, 1, 0, 0, b"abc"))
    with pytest.raises(protocol.DecodeError):
        protocol.decode(frame[:5])


@pytest.mark.parametrize("mod", [
    "common", "config", "protocol", "sensor.detector", "sensor.builder", "sensor.scheduler",
    "sensor.retention", "sensor.resume", "server.server", "simulator.generator",
    "simulator.channel", "simulator.baselines", "simulator.metrics", "simulator.run_experiments"])
def test_all_modules_import(mod):
    importlib.import_module(mod)


def test_baseline_is_60_seconds_and_matches_submitted_design():
    assert DEFAULT.sample_period_s == 60
    assert DEFAULT.ewma_alpha(60) == 0.5
    assert (DEFAULT.window_s, DEFAULT.confirm_span_s, DEFAULT.min_hits) == (300, 180, 3)
    assert DEFAULT.bin_s == 300


@pytest.mark.parametrize("period,window,min_hits,bin_s", [
    (10, 300, 3, 300), (30, 300, 3, 300), (60, 300, 3, 300), (300, 600, 2, 1500)])
def test_derived_values_per_interval(period, window, min_hits, bin_s):
    cfg = dataclasses.replace(DEFAULT, sample_period_s=period)
    assert (cfg.window_s, cfg.min_hits, cfg.bin_s) == (window, min_hits, bin_s)


def test_bad_interval_is_rejected():
    with pytest.raises(ValueError):
        dataclasses.replace(DEFAULT, sample_period_s=45)


def test_wire_sizes_and_long_outage_fits():
    assert struct.calcsize(protocol.ALERT_FMT) == 15
    assert struct.calcsize(protocol.ALERT_FMT) + DEFAULT.overhead_bytes <= 24
    curve = (struct.calcsize(protocol.CURVE_BASE_FMT)
             + DEFAULT.max_points_per_packet * struct.calcsize(protocol.CURVE_POINT_FMT))
    assert curve <= DEFAULT.max_payload_bytes
    struct.pack(protocol.CURVE_BASE_FMT, DEFAULT.long_outage_s)
