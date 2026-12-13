import dataclasses
import inspect

import pytest

import protocol
from common import ItemState, Packet, PacketType, Reading
from config import DEFAULT
from sensor import scheduler
from sensor.node import AdaptiveStrategy, OurStrategy, Spec
from sensor.resume import ResumeState
from server.server import Server
from simulator.accounting import Account
from simulator.channel import Window, transmit
from tests.test_end_to_end import node_with_storm, storm

LIMIT = DEFAULT.plan_limit_bytes


def kinds(frames):
    return [protocol.decode(f).type for f in frames]


def layer_of(frame):
    return protocol.decode(frame).layer >> 4


def send_all(node, server, frames, now):
    ack = None
    for f in frames:
        ack = server.receive(f, now)
    node.on_ack(ack)
    return ack


# --- ACK and resume -------------------------------------------------------------------
def test_ack_marks_items_and_stops_retransmission():
    node, now = node_with_storm()
    frames = node.plan_contact(LIMIT, now)
    assert set(node.resume.states.values()) == {ItemState.SENT_UNACKED}
    ack = send_all(node, Server(), frames, now)
    assert len(ack) <= 16
    assert set(node.resume.states.values()) == {ItemState.ACKED}
    assert PacketType.ALERT not in kinds(node.plan_contact(LIMIT, now + 60))
    assert PacketType.CURVE not in kinds(node.plan_contact(LIMIT, now + 120))


def test_lost_ack_resends_and_server_does_not_count_it_twice():
    node, now = node_with_storm()
    server = Server()
    for f in node.plan_contact(LIMIT, now):
        server.receive(f, now)
    before = (list(server.evidence), dict(server.points), dict(server.alerts))
    again = node.plan_contact(LIMIT, now)                      # ACK never arrived
    assert kinds(again)[0] == PacketType.ALERT
    for f in again:
        assert server.receive(f, now) is not None              # still acknowledged
    assert server.duplicates >= len(again) - 1
    assert (server.evidence, server.points) == before[:2]
    assert server.alerts.keys() == before[2].keys()


def test_old_version_ack_cannot_acknowledge_new_version():
    r = ResumeState(1)
    old = r.register(1, 0, "v1")
    r.new_contact()
    r.queued(0, ("alert", 1, "v1", old))
    stale = protocol.encode_ack(1, r.contact, {0})
    r.new_contact()
    new = r.register(1, 0, "v2")
    r.queued(0, ("alert", 1, "v2", new))
    r.apply_ack(stale)
    assert new[2] == old[2] + 1
    assert r.states[new] == ItemState.SENT_UNACKED and r.alerts == {}


def test_ack_is_at_most_16_bytes():
    assert len(protocol.encode_ack(1, 1, range(protocol.MAX_ACK_SEQS))) == 16
    with pytest.raises(ValueError):
        protocol.encode_ack(1, 1, [protocol.MAX_ACK_SEQS])


def lose_first(node, now):
    """Deliver everything except frame 0, and return the ACK to the sensor."""
    server = Server()
    ack = None
    node.resume.points.clear()            # keep frames queued behind the alert, so that
    node.resume.background_t_s = -1       # there is evidence the alert itself went out
    for f in node.plan_contact(LIMIT, now)[1:]:
        ack = server.receive(f, now) or ack
    node.on_ack(ack)


def test_alert_retry_cap_demotes_but_keeps_the_alert():
    node, now = node_with_storm()
    for _ in range(DEFAULT.retry_cap + 1):                     # first send + 3 retries
        lose_first(node, now)
    key = next(k for k in node.resume.failures)
    assert not node.resume.retries_exhausted((key[0], key[1], key[2] + 1))
    frames = node.plan_contact(LIMIT, now)
    assert node.resume.retries_exhausted(key)
    assert kinds(frames)[0] == PacketType.ALERT and 1 in node.events


def test_capped_alert_goes_behind_fresh_alerts_but_before_curves():
    levels = [2.0] * 5 + [3.5] * 5 + [2.0] * 45                 # event 1
    node = OurStrategy()
    for i, v in enumerate(levels):
        node.on_reading(Reading(i * 60, v))
    for _ in range(DEFAULT.retry_cap + 1):
        lose_first(node, 3300)
    for i, v in enumerate([3.2] * 3, start=55):                # event 2, lower peak
        node.on_reading(Reading(i * 60, v))
    packets = [protocol.decode(f) for f in node.plan_contact(LIMIT, 3420)]
    assert [(p.type, p.event_id) for p in packets[:2]] == [(PacketType.ALERT, 2), (PacketType.ALERT, 1)]


def test_reboot_offers_everything_again():
    node, now = node_with_storm()
    server = Server()
    first = node.plan_contact(LIMIT, now)
    send_all(node, server, first, now)
    node.reboot()
    assert set(node.resume.states.values()) == {ItemState.UNSENT}
    again = node.plan_contact(LIMIT, now)
    assert kinds(again)[0] == PacketType.ALERT and PacketType.CURVE in kinds(again)
    held = dict(server.points)
    for f in again:
        server.receive(f, now)
    assert server.points == held


# --- adaptive scheduler ---------------------------------------------------------------
def test_adaptive_keeps_classes_and_parents():
    node = AdaptiveStrategy()
    for r in storm():
        node.on_reading(r)
    fixed = node_with_storm()[0].plan_contact(LIMIT, storm()[-1].t_s)
    frames = node.plan_contact(LIMIT, storm()[-1].t_s)
    rank = [{PacketType.ALERT: 0, PacketType.BACKGROUND: 9}.get(t, 1 if layer_of(f) == 1 else 2)
            for f, t in zip(frames, kinds(frames))]
    assert rank == sorted(rank) and node.rdo_fallbacks == 0
    assert sorted(f[6:-2] for f in frames) == sorted(f[6:-2] for f in fixed)


def fine_spec(layer, times, n=0, data=()):
    level = {r.t_s: r.level_m for r in data}
    payload = protocol.encode_curve([(10000 - t, round(level.get(t, 2.0) * 100)) for t in times])
    return Spec(PacketType.CURVE, 1, layer << 4 | n, payload, ("curve", 1, tuple(times), None))


def test_ranking_is_gain_per_encoded_byte_and_is_recomputed():
    # flat line known at the ends; bumps at 300 (big) and 700 (small)
    data = [Reading(t, {300: 4.0, 700: 2.5}.get(t, 2.0)) for t in range(0, 1001, 100)]
    known = {1: {0: 2.0, 1000: 2.0}}
    small, big = fine_spec(2, [600, 700, 800], data=data), fine_spec(2, [200, 300, 400], 1, data)
    duplicate = fine_spec(2, [200, 300, 400], 2, data)
    trace = []
    order = scheduler.rank_fine_rdo([small, big, duplicate], {1: data}, known, trace=trace)
    assert order[0] is big and order[1] is small        # duplicate gains nothing once big is in
    spec, score = trace[0]
    assert len(protocol.encode(Packet(spec.type, 1, 0, 0, 1, spec.layer, spec.payload))) \
        == scheduler.frame_size(spec)
    assert score > trace[1][1] > 0 and trace[2][1] == 0


def test_l3_never_precedes_its_l2():
    data = [Reading(t, {500: 4.0}.get(t, 2.0)) for t in range(0, 1001, 100)]
    parent, child = fine_spec(2, [100, 900], data=data), fine_spec(3, [400, 500, 600], data=data)
    order = scheduler.rank_fine_rdo([child, parent], {1: data}, {1: {0: 2.0, 1000: 2.0}})
    assert order == [parent, child]


def test_threshold_weight_is_neutral_by_default():
    assert list(scheduler.sample_weights([2.0, 3.0, 4.0])) == [1.0, 1.0, 1.0]
    cfg = dataclasses.replace(DEFAULT, rdo_threshold_weight=2.0)
    assert list(scheduler.sample_weights([2.0, 3.0, 4.0], cfg)) == [1.0, 2.0, 2.0]


def test_fallback_keeps_fixed_order():
    calls = []
    fine = [fine_spec(2, [100]), fine_spec(3, [200])]
    out = scheduler.plan_contact_greedy(LIMIT, [], [], fine, [], False, {}, {},
                                        on_fallback=lambda: calls.append(1))
    assert out == fine and calls == [1]


def test_no_scheduler_function_accepts_window_capacity():
    for fn in (scheduler.rank_fine_rdo, scheduler.plan_contact_greedy, OurStrategy.plan_contact):
        assert not any("capacity" in p or "window" in p for p in inspect.signature(fn).parameters)


# --- fairness -------------------------------------------------------------------------
def test_fairness_counter_resets_only_on_background_ack():
    node, now = node_with_storm()
    server = Server()
    for _ in range(DEFAULT.routine_every_n_contacts):
        frames = node.plan_contact(LIMIT, now)
        assert kinds(frames)[0] == PacketType.ALERT            # alert unaffected
    node.on_ack(server.receive(frames[0], now))                # background not delivered
    assert node.resume.since_background == DEFAULT.routine_every_n_contacts
    frames = node.plan_contact(LIMIT, now)
    assert kinds(frames)[-1] == PacketType.BACKGROUND
    send_all(node, server, frames, now)
    assert node.resume.since_background == 0


# --- byte accounting ------------------------------------------------------------------
def test_bytes_separate_sent_received_acked_and_retransmitted():
    node, now = node_with_storm()
    account = Account()
    window = Window(0, 0, now, 2.0, 10_000)
    cfg = dataclasses.replace(DEFAULT, packet_loss=0.0)
    for _ in range(2):                                          # ACK lost both times
        frames = node.plan_contact(LIMIT, now)
        sent, arrived, used = transmit(frames, window, cfg)
        account.contact(frames, sent, arrived, used, set(), now)
    total = account.sent_bytes
    assert account.retx_bytes == total // 2
    assert account.received_bytes == total and account.new_received_bytes == total // 2
    assert account.acked_bytes == 0
    account.ack_bytes = 5
    assert account.total_bytes == total + 5


def test_cut_off_frame_is_not_delivered():
    node, now = node_with_storm()
    frames = node.plan_contact(LIMIT, now)
    window = Window(0, 0, now, 2.0, len(frames[0]) + 3)
    account = Account()
    sent, arrived, used = transmit(frames, window, dataclasses.replace(DEFAULT, packet_loss=0.0))
    account.contact(frames, sent, arrived, used, {0}, now)
    assert sent == [0] and account.cut_off_bytes == 3
    assert account.queued_not_sent == len(frames) - 1 and account.acked_bytes == len(frames[0])
