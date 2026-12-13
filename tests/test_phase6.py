"""Phase 6: regression tests for bugs found by long-running integration, plus end-to-end checks."""
import dataclasses

import numpy as np

import protocol
from common import PacketType, Reading
from config import DEFAULT
from sensor.node import AdaptiveStrategy
from server.server import Server, Stage
from simulator.generator import generate_scenario
from simulator.channel import generate_windows
from simulator.generator import HORIZON_S
from simulator.run_experiments import simulate
from phase6 import scenarios
from phase6.trace import Recorder


def feed(node, t, values):
    for v in values:
        node.on_reading(Reading(t, v))
        t += 60
    return t


def contact(node, server, t):
    ack = None
    for f in node.plan_contact(10 ** 5, t):
        ack = server.receive(f, t) or ack
    node.on_ack(ack)


def rise(h):
    return [2.0 + (h - 2) * i / 10 for i in range(1, 11)] + [h] * 10 + [2.0] * 60


def system():
    node, server = AdaptiveStrategy(), Server()
    return node, server, feed(node, 0, [2.0] * 30)


def test_full_event_store_does_not_drop_the_new_event():
    node, server, t = system()
    for _ in range(DEFAULT.e_max):
        t = feed(node, t, rise(4.3))
        contact(node, server, t)
    t = feed(node, t, rise(3.5))
    contact(node, server, t)
    assert DEFAULT.e_max + 1 in server.alerts
    assert len(node.events) <= DEFAULT.e_max + 1


def test_reused_event_id_is_not_merged_with_the_old_event():
    node, server, t = system()
    for _ in range(255):
        t = feed(node, t, rise(3.5))
        contact(node, server, t)
    new_start = t
    t = feed(node, t, rise(3.6))
    contact(node, server, t)
    view = server.view(1)
    assert view.start_t_s >= new_start
    assert view.curve[0][0] >= new_start - DEFAULT.pre_event_s


def test_sender_state_stays_bounded():
    node, server, t = system()
    sizes = []
    for k in range(600):
        t = feed(node, t, [2.0] * 5)
        contact(node, server, t)
        sizes.append(len(node.resume.states))
    assert max(sizes[300:]) == max(sizes[:300])


def test_very_long_event_respects_the_buffer_limit():
    node, _, t = system()
    feed(node, t, [4.2] * 8000)
    assert sum(len(d) for _, d in node.events.values()) <= DEFAULT.buffer_capacity
    assert max(r.level_m for _, d in node.events.values() for r in d) == 4.2


def test_status_order_switch():
    for yields in (False, True):
        cfg = dataclasses.replace(DEFAULT, status_yields=yields)
        node, server = AdaptiveStrategy(cfg), Server(cfg)
        t = feed(node, 0, [2.0] * 30 + rise(4.3)[:20])
        first = node.plan_contact(500, t)
        node.on_ack(server.receive(first[0], t))                 # only the alert arrives
        kinds = [protocol.decode(f).type for f in node.plan_contact(500, t + 1)]
        assert (kinds[0] == PacketType.STATUS) is not yields
        if yields:
            assert kinds.index(PacketType.CURVE) < kinds.index(PacketType.STATUS)


def test_complete_reconstruction_is_within_the_quantised_error_bound():
    for seed in range(10):
        readings, _ = generate_scenario(seed)
        node, server = AdaptiveStrategy(), Server()
        for r in readings:
            node.on_reading(r)
        for k in range(6):
            contact(node, server, readings[-1].t_s + 600 * k)
        for ev_id, (_, data) in node.events.items():
            view = server.view(ev_id)
            assert view.stage == Stage.COMPLETE
            t, y = zip(*view.curve)
            inside = [r for r in data if t[0] <= r.t_s <= t[-1]]
            err = np.abs(np.interp([r.t_s for r in inside], t, y) - [r.level_m for r in inside])
            assert err.max() <= DEFAULT.eps_fine + 0.0051


def test_all_end_to_end_scenarios_pass():
    for name, _, fn in scenarios.SCENARIOS:
        assert fn()[0], name


def test_tracing_does_not_change_the_run_and_is_replayable():
    readings, _ = generate_scenario(3)
    windows = list(generate_windows(3, HORIZON_S, 60))
    rec = Recorder()
    _, a, x = simulate(AdaptiveStrategy, readings, windows)
    _, b, y = simulate(AdaptiveStrategy, readings, windows, tap=rec)
    assert a.points == b.points and x.total_bytes == y.total_bytes
    kinds = {r["type"] for r in rec.records}
    assert {"sensor_reading", "event_detected", "scheduling_decision", "packet_transmission",
            "ack_received", "gateway_reconstruction"} <= kinds
