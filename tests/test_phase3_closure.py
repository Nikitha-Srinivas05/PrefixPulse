"""Regression tests for the Phase 3 closure corrections."""
import dataclasses

import numpy as np
import pytest

import protocol
from common import PacketType, Reading
from config import DEFAULT
from sensor import scheduler
from sensor.node import AdaptiveStrategy, OurStrategy, Spec
from server.server import Server
from simulator.accounting import Account
from simulator.channel import Window, transmit

LIMIT = DEFAULT.plan_limit_bytes


def bumpy():
    """A rise with ripples of three sizes, so that L1, L2 and L3 all exist."""
    ripple = [0, 0.02, 0.2, 0.02, 0, -0.06, 0, 0.05]
    levels = [2.0] * 10 + [2.0 + 0.08 * i + ripple[i % 8] for i in range(30)]
    return [Reading(i * 60, v) for i, v in enumerate(levels)]


def make(cls=OurStrategy):
    node = cls()
    for r in bumpy():
        node.on_reading(r)
    return node, bumpy()[-1].t_s


def packets(frames):
    return [protocol.decode(f) for f in frames]


def curve(frames, layer):
    return [f for f, p in zip(frames, packets(frames))
            if p.type == PacketType.CURVE and p.layer >> 4 == layer]


def deliver(node, server, frames, now, lose=()):
    ack = None
    for f in frames:
        if f not in lose:
            ack = server.receive(f, now) or ack
    node.on_ack(ack)
    return ack


def held_layers(server):
    return {layer for _, layer in server.event_points.get(1, {}).values()}


def test_fixture_has_all_layers():
    node, now = make()
    frames = node.plan_contact(LIMIT, now)
    assert curve(frames, 1) and curve(frames, 2) and curve(frames, 3)


# --- wire values ------------------------------------------------------------------------
def test_rdo_uses_the_value_the_receiver_decodes():
    data = [Reading(0, 2.0), Reading(100, 2.00499), Reading(200, 2.0)]
    spec = Spec(PacketType.CURVE, 1, 2 << 4, protocol.encode_curve([(100, 200)]),
                ("curve", 1, (100,), None))
    level_at = {r.t_s: r.level_m for r in data}
    assert level_at[100] != 2.0
    assert scheduler.candidate_points(spec, level_at) == {100: 2.0}
    trace = []
    scheduler.rank_fine_rdo([spec], {1: data}, {1: {0: 2.0, 200: 2.0}}, trace=trace)
    assert trace[0][1] == 0          # raw values would have shown a gain the wire cannot give


# --- parent completeness ----------------------------------------------------------------
def test_child_is_refused_without_l1_and_accepted_after_it_arrives():
    node, now = make()
    server = Server()
    first = node.plan_contact(LIMIT, now)
    deliver(node, server, first, now, lose=curve(first, 1)[:1])   # L1 partly missing
    assert held_layers(server) <= {1} and server.deferred > 0
    second = node.plan_contact(LIMIT, now + 60)
    assert curve(second, 1) and curve(second, 2)                  # both offered again
    deliver(node, server, second, now + 60)
    assert {2, 3} <= held_layers(server)


def test_partial_l2_does_not_unlock_l3():
    node, now = make()
    server = Server()
    first = node.plan_contact(LIMIT, now)
    deliver(node, server, first, now, lose=curve(first, 2)[-1:])
    assert 3 not in held_layers(server)
    assert server.reconstruct(1)[1] != DEFAULT.eps_mid


def test_band_only_for_proven_layers():
    node, now = make()
    frames = node.plan_contact(LIMIT, now)
    server = Server()
    deliver(node, server, frames, now, lose=curve(frames, 1)[:1])
    assert server.reconstruct(1)[1] is None
    node, now = make()
    server = Server()
    deliver(node, server, node.plan_contact(LIMIT, now), now)
    assert server.reconstruct(1)[1] == DEFAULT.eps_mid            # L3 itself is never proven


def test_duplicates_are_idempotent_and_do_not_fake_parent_count():
    node, now = make()
    frames = node.plan_contact(LIMIT, now)
    l1, l2 = curve(frames, 1), curve(frames, 2)
    server = Server()
    l3 = curve(frames, 3)
    assert protocol.decode(l3[0]).flags >= 2
    for _ in range(5):
        server.receive(l1[0], now)               # one parent repeated, no L2 at all
    server.receive(l3[0], now)
    assert server.deferred == 1
    server = Server()
    for f in l1 + l2:
        server.receive(f, now)
    before = dict(server.points)
    for f in l1 + l2:
        assert server.receive(f, now) is not None
    assert server.points == before and server.duplicates == len(l1 + l2)


def test_queue_never_holds_a_child_without_its_parents():
    node, now = make()
    for limit in range(30, 400, 17):
        frames = node.plan_contact(limit, now)
        for p in packets(frames):
            if p.type == PacketType.CURVE and p.layer >> 4 > 1:
                coarser = sum(len(curve(frames, n)) for n in range(1, p.layer >> 4))
                assert p.flags <= coarser


# --- fairness -----------------------------------------------------------------------------
def test_fairness_never_displaces_alert_or_coarse():
    alerts, coarse, fine, bg = [b"a" * 23], [b"c" * 44, b"d" * 44], [b"f" * 44], [b"z" * 40]
    q = scheduler.build_queue(alerts, coarse, fine, bg, True, 23 + 88)
    assert q == alerts + coarse
    q = scheduler.build_queue(alerts, coarse, fine, bg, True, 23 + 88 + 44)
    assert q == alerts + coarse + bg                             # only fine gives way


def test_background_stays_pending_when_it_does_not_fit():
    node, now = make()
    node.resume.since_background = 99
    server = Server()
    frames = node.plan_contact(LIMIT, now)
    deliver(node, server, frames[:1], now)
    assert node.resume.background_t_s == -1
    assert PacketType.BACKGROUND in [p.type for p in packets(node.plan_contact(LIMIT, now + 60))]


# --- alert updates ------------------------------------------------------------------------
def alert_after(latest):
    node = OurStrategy()
    for i, v in enumerate([2.0] * 5 + [3.8] * 6):
        node.on_reading(Reading(i * 60, v))
    server = Server()
    first = node.plan_contact(LIMIT, 600)
    deliver(node, server, first, 600)
    node.on_reading(Reading(660, latest))
    return node, server, first, node.plan_contact(LIMIT, 660)


def test_alert_is_reoffered_when_latest_level_moves():
    node, server, first, again = alert_after(3.2)
    assert packets(again)[0].type == PacketType.ALERT
    server.receive(again[0], 660)
    assert server.alerts[1][0].latest_level_m == 3.2
    account = Account()
    cfg = dataclasses.replace(DEFAULT, packet_loss=0.0)
    for frames, t in ((first[:1], 600), (again[:1], 660)):
        sent, arrived, used = transmit(frames, Window(0, 0, t, 2.0, 500), cfg)
        account.contact(frames, sent, arrived, used, set(), t)
    assert account.retx_bytes == 0                               # new content, not a resend


def test_insignificant_change_is_not_a_new_alert():
    node, _, _, _ = alert_after(3.8)
    ev = node.events[1][0]
    old = node.resume.alerts[1]
    assert not node._changed(old, node._snapshot(ev, old[4] + 0.05))
    assert node._changed(old, node._snapshot(ev, old[4] + 0.20))


# --- retries and lost ACKs ----------------------------------------------------------------
def test_cut_off_or_silent_contacts_use_no_retry():
    node, now = make()
    for i in range(10):
        node.plan_contact(LIMIT, now + i)
    assert node.resume.failures == {}


def test_lost_ack_is_retransmitted_then_stops_once_confirmed():
    node, now = make()
    server = Server()
    for f in node.plan_contact(LIMIT, now):
        server.receive(f, now)                                   # ACK lost
    again = node.plan_contact(LIMIT, now + 60)
    assert packets(again)[0].type == PacketType.ALERT and curve(again, 2)
    deliver(node, server, again, now + 60)
    later = node.plan_contact(LIMIT, now + 120)
    assert not curve(later, 1) and not curve(later, 2)


# --- identifiers --------------------------------------------------------------------------
def test_stale_ack_with_reused_contact_id_is_rejected():
    node, now = make()
    server = Server()
    old = None
    for f in node.plan_contact(LIMIT, now):
        old = server.receive(f, now)
    for i in range(256):
        node.plan_contact(LIMIT, now + 1 + i)
    assert node.resume.contact == protocol.decode_ack(old)[1]
    node.on_ack(old)
    assert node.resume.alerts == {} and node.resume.points == {}


@pytest.mark.parametrize("count,queued,left", [(15, 15, 0), (16, 15, 1)])
def test_chunk_boundary_is_never_truncated_into_a_collision(count, queued, left):
    node = OurStrategy()
    points = [(t, 300) for t in range(count * 8)]
    specs, fits = node._curve_specs(type("E", (), {"id": 1, "start_t_s": 0})(), 1, points,
                                    count * 8, 0)
    assert len(specs) == queued and len({s.layer for s in specs}) == queued
    assert fits == (left == 0) and node.deferred_chunks == left


# --- RDO metadata and gains ---------------------------------------------------------------
DATA = [Reading(t, {300: 4.0}.get(t, 2.0)) for t in range(0, 1001, 100)]
KNOWN = {1: {0: 2.0, 1000: 2.0}}


def spec(times, layer=2, event=1, note=None, flags=0, n=0):
    values = [round(dict((r.t_s, r.level_m) for r in DATA).get(t, 2.0) * 100) for t in times]
    payload = protocol.encode_curve([(10000 - t, v) for t, v in zip(times, values)])
    return Spec(PacketType.CURVE, event, layer << 4 | n, payload,
                note or ("curve", event, tuple(times), None), flags)


@pytest.mark.parametrize("bad", [
    spec([300], note=("curve", 1, (), None)),                 # missing timestamps
    spec([300], note=("curve", 2, (300,), None)),             # wrong event
    spec([300], layer=1),                                     # wrong layer
    spec([300], note=("curve", 1, (301,), None)),             # no such reading
    spec([200, 300], note=("curve", 1, (300,), None)),        # payload disagrees
    spec([300], flags=2),                                     # parent not present
])
def test_bad_metadata_falls_back_to_fixed_order(bad):
    calls = []
    good = spec([500], n=1)
    out = scheduler.plan_contact_greedy(LIMIT, [], [], [good, bad], [], False, {1: DATA}, KNOWN,
                                        on_fallback=lambda: calls.append(1))
    assert out == [good, bad] and calls == [1]


def test_identical_overlapping_acked_zero_and_negative_candidates():
    peak = spec([200, 300, 400])
    same = spec([200, 300, 400], n=1)
    overlap = spec([300, 400, 500], n=2)
    acked = spec([0, 1000], n=3)
    trace = []
    order = scheduler.rank_fine_rdo([acked, peak, same, overlap], {1: DATA}, KNOWN, trace=trace)
    assert order[0] is peak and len(order) == 4
    assert dict((id(s), g) for s, g in trace)[id(acked)] == 0
    assert dict((id(s), g) for s, g in trace)[id(same)] == 0       # gain recalculated
    # negative gain: adding only the peak to a sparse line can raise the error
    flat = [Reading(t, 4.0 if t == 500 else 2.0) for t in range(0, 1001, 100)]
    lone = Spec(PacketType.CURVE, 1, 2 << 4, protocol.encode_curve([(500, 400)]),
                ("curve", 1, (500,), None))
    times, levels = np.array([r.t_s for r in flat]), np.array([r.level_m for r in flat])
    weights = np.ones(len(flat))
    before = scheduler.distortion(times, levels, weights, KNOWN[1])
    assert before - scheduler.distortion(times, levels, weights, {**KNOWN[1], 500: 4.0}) < 0
    trace = []
    assert scheduler.rank_fine_rdo([lone], {1: flat}, KNOWN, trace=trace) == [lone]
    assert trace[0][1] == 0.0                                  # not positive, still queued
