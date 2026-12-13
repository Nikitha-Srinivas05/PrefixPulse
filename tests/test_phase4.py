"""Phase 4: retention stages, safe degradation, recovery, retention ladder, metrics."""
import dataclasses

import pytest

import protocol
from common import Packet, PacketType, Reading
from config import DEFAULT
from sensor.node import AdaptiveStrategy, OurStrategy
from server.server import Server, Stage
from simulator.channel import generate_windows
from simulator.generator import HORIZON_S, generate_scenario
from simulator.prefix_test import CFG, all_cuts, make as build, matrix, storm
from simulator.retention_metrics import RetentionRecorder, curve_rmse
from simulator.run_experiments import simulate

NOW = storm()[-1].t_s
BOTH = [OurStrategy, AdaptiveStrategy]


def make(cls=OurStrategy, cfg=DEFAULT):
    return build(cls, storm(), cfg)


def layer(frame):
    p = protocol.decode(frame)
    return p.layer >> 4 if p.type == PacketType.CURVE else 0


def send(node, server, frames, now=NOW, ack=True):
    last = None
    for f in frames:
        last = server.receive(f, now) or last
    if ack:
        node.on_ack(last)
    return last


def queued(node, now=NOW):
    return node.plan_contact(500, now)


# --- stages ------------------------------------------------------------------------------
@pytest.mark.parametrize("cls", BOTH)
def test_stages_advance_in_one_event(cls):
    node, server = make(cls), Server()
    frames, seen = queued(node), []
    for f in frames:
        server.receive(f, NOW)
        seen.append(server.view(1).stage)
    assert seen == sorted(seen)
    assert seen[0] == Stage.ALERT_ONLY and Stage.COARSE in seen and Stage.PARTIAL_FINE in seen
    assert seen[-1] == Stage.COMPLETE and list(server.alerts) == [1]
    assert server.view(1).missing == () and server.view(1).bound_m == DEFAULT.eps_fine


@pytest.mark.parametrize("cls", BOTH)
def test_matrix_is_safe_and_resumes(cls):
    for row in matrix(cls, gap_s=72 * 3600):          # prolonged interruption
        assert row["resumes_to_complete"] and row["last_valid_preserved"]
        assert (row["stage"] == "COMPLETE") == (row["cut"] == "after complete transmission")


def test_all_cuts_invariants_hold():
    checks, _ = all_cuts(AdaptiveStrategy, 3)
    assert checks["cuts"] > 0 and checks["alert_first_%"] == 100.0
    for key in ("false_complete", "coarse_missing", "held_point_changed", "resume_failed"):
        assert checks[key] == 0, key


def test_missing_frame_in_the_middle_is_not_complete():
    node, server = make(), Server()
    frames = queued(node)
    lost = [f for f in frames if layer(f) == 3][0]          # not the final frame
    send(node, server, [f for f in frames if f != lost])
    assert server.view(1).stage == Stage.PARTIAL_FINE
    send(node, server, queued(node, NOW + 60), NOW + 60)
    assert server.view(1).stage == Stage.COMPLETE


def test_new_data_revokes_completeness():
    node, server = make(), Server()
    send(node, server, queued(node))
    assert server.view(1).stage == Stage.COMPLETE
    for i in range(1, 8):
        node.on_reading(Reading(NOW + 60 * i, 4.4 + 0.15 * i))
    later = NOW + 420
    send(node, server, queued(node, later)[:1], later)      # only the new alert gets through
    assert server.view(1).stage < Stage.COMPLETE


def test_overflowing_l1_is_never_called_complete(monkeypatch):
    monkeypatch.setattr(protocol, "MAX_CHUNKS", 1)
    monkeypatch.setattr(protocol, "split_curve", lambda pts: [pts[i:i + 2] for i in range(0, len(pts), 2)])
    node, server = make(), Server()
    send(node, server, queued(node))
    assert not server.view(1).coarse_complete and server.view(1).stage == Stage.ALERT_ONLY


# --- wire ----------------------------------------------------------------------------------
def test_final_marker_round_trips_without_changing_size_or_layer():
    body = protocol.encode_curve([(10, 200)])
    plain = protocol.encode(Packet(PacketType.CURVE, 1, 1, 0, 1, 3 << 4, body))
    final = protocol.encode(Packet(PacketType.CURVE, 1, 1, 0, 1, 3 << 4, body, final=True))
    p = protocol.decode(final)
    assert len(plain) == len(final) and p.final and p.layer == 3 << 4
    assert not protocol.decode(plain).final


# --- duplicates, order, ACK ---------------------------------------------------------------
def state(server):
    return server.view(1), sorted(server.points.items()), len(server.evidence)


def test_duplicate_packets_change_nothing():
    node, server = make(), Server()
    frames = queued(node)
    send(node, server, frames)
    before = state(server)
    send(node, server, frames)
    assert state(server) == before and server.duplicates == len(frames) and len(server.alerts) == 1


def test_older_alert_never_replaces_newer():
    node, server = make(), Server()
    old = queued(node)
    for i in range(1, 6):
        node.on_reading(Reading(NOW + 60 * i, 4.4 + 0.2 * i))
    new = queued(node, NOW + 300)
    send(node, server, new, NOW + 300)
    before = state(server)[0]
    assert server.receive(old[0], NOW) is None and server.stale == 1       # late arrival
    assert server.view(1).alert == before.alert


def test_late_duplicate_does_not_disturb_current_contact():
    node, server = make(), Server()
    first = queued(node)
    server.receive(first[0], NOW)
    second = queued(node, NOW + 60)
    server.receive(second[0], NOW + 60)
    server.receive(second[1], NOW + 60)
    server.receive(first[0], NOW)
    ack = None
    for f in second[2:]:
        ack = server.receive(f, NOW + 60)
    assert protocol.decode_ack(ack)[2] == list(range(len(second)))


@pytest.mark.parametrize("cls", BOTH)
def test_reversed_order_is_safe_and_recovers(cls):
    node, server = make(cls), Server()
    send(node, server, queued(node)[::-1])
    assert server.view(1).stage != Stage.COMPLETE or not server.deferred
    send(node, server, queued(node, NOW + 60), NOW + 60)
    assert server.view(1).stage == Stage.COMPLETE


def test_lost_ack_resends_without_duplicate_data():
    node, server = make(), Server()
    first = queued(node)
    send(node, server, first, ack=False)
    before = sorted(server.points.items())
    send(node, server, queued(node, NOW + 60), NOW + 60)
    assert sorted(server.points.items()) == before and server.duplicates >= len(first) - 1
    assert server.view(1).stage == Stage.COMPLETE


def test_duplicate_and_delayed_ack():
    node, server = make(), Server()
    ack = send(node, server, queued(node))
    acked = {k: set(v) for k, v in node.resume.points.items()}
    node.on_ack(ack)
    assert node.resume.points == acked and not any(layer(f) for f in queued(node, NOW + 60)
                                                  if protocol.decode(f).event_id)
    node2, server2 = make(), Server()
    late = send(node2, server2, queued(node2), ack=False)
    queued(node2, NOW + 60)                      # a new contact has started
    node2.on_ack(late)
    assert not node2.resume.points               # safely ignored: data stays recoverable


def test_repeated_interruptions_one_frame_per_window():
    node, server = make(), Server()
    for i in range(1, 30):
        send(node, server, queued(node, NOW + 60 * i)[:2], NOW + 60 * i)
        if server.view(1).stage == Stage.COMPLETE:
            break
    assert server.view(1).coarse_complete


def test_gateway_restart_with_snapshot():
    node, server = make(), Server()
    frames = queued(node)
    send(node, server, frames[:3])
    server = Server.restore(server.snapshot())
    assert server.view(1).coarse_complete
    send(node, server, queued(node, NOW + 60), NOW + 60)
    assert server.view(1).stage == Stage.COMPLETE


# --- retention ladder -----------------------------------------------------------------------
def small(capacity):
    return dataclasses.replace(DEFAULT, buffer_capacity=capacity)


def test_no_pressure_no_degradation():
    node = make()
    assert not node.retained and not node.retention.log


@pytest.mark.parametrize("capacity,level", [(30, 1), (14, 2), (3, 3)])
def test_ladder_degrades_records_and_announces(capacity, level):
    node, server = make(cfg=small(capacity)), Server()
    assert node.retained[1] >= level and node.retention.log and node.events[1][0].degraded
    frames = queued(node)
    types = [protocol.decode(f).type for f in frames]
    assert types[0] == PacketType.ALERT and PacketType.DEGRADATION in types
    send(node, server, frames)
    v = server.view(1)
    assert v.stage != Stage.COMPLETE and v.degraded_level == node.retained[1]
    assert "refinements_dropped_at_sensor" in v.missing
    assert not any(protocol.decode(f).type == PacketType.DEGRADATION for f in queued(node, NOW + 60))


def test_delivered_closed_events_are_dropped_first():
    node, server = make(), Server()
    for i in range(1, 40):
        node.on_reading(Reading(NOW + 60 * i, 2.0))
    later = NOW + 60 * 39
    send(node, server, queued(node, later), later)
    node.cfg = node.retention.cfg = small(10)
    node.retention.enforce(node)
    assert not node.events and node.retention.log == [(1, "dropped_acked")]


# --- metrics and determinism --------------------------------------------------------------
def run_metrics(seed):
    readings, _ = generate_scenario(seed)
    recorder = RetentionRecorder(DEFAULT)
    windows = list(generate_windows(seed, HORIZON_S, 100))
    _, server, _ = simulate(OurStrategy, readings, windows, DEFAULT,
                            lambda n, s, t: recorder.observe(n, s, t))
    return recorder.summary(server)


def test_metrics_are_bounded_and_deterministic():
    m = run_metrics(3)
    assert m == run_metrics(3)
    assert 0 <= m["complete"] <= m["coarse"] <= m["alert"] <= m["events"]
    assert m["fine_have"] <= m["fine_total"] and m["identity_ok"] == m["identity_checked"]
    assert m["resumed_complete"] <= m["interrupted"]


def test_curve_rmse_does_not_fill_in():
    data = [Reading(0, 1.0), Reading(10, 2.0)]
    assert curve_rmse([(0, 1.0)], data) is None
    assert curve_rmse([(0, 1.0), (10, 2.0)], data) == 0


def test_scenario_knobs_default_to_phase3():
    assert generate_scenario(5)[0] == generate_scenario(5, duration_scale=1.0, height_scale=1.0)[0]


def test_lost_alert_does_not_leave_a_delivered_curve_incomplete():
    """Curves arrive and are ACKed, the alert frame is lost, then only the alert is resent."""
    node, server = make(), Server()
    send(node, server, queued(node)[1:])
    assert server.view(1).stage == Stage.NOTHING
    again = queued(node, NOW + 60)
    assert not any(layer(f) for f in again if protocol.decode(f).event_id)
    send(node, server, again, NOW + 60)
    assert server.view(1).stage == Stage.COMPLETE


def test_completeness_is_never_claimed_with_points_missing():
    readings, _ = generate_scenario(11)
    recorder = RetentionRecorder(DEFAULT)
    simulate(OurStrategy, readings, list(generate_windows(11, HORIZON_S, 100)), DEFAULT,
             lambda n, s, t: recorder.observe(n, s, t))
    assert recorder.false_complete == 0
