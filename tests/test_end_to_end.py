import dataclasses

import protocol
from common import PacketType, Reading
from config import DEFAULT
from sensor.builder import build_layers, simplify
from sensor.node import OurStrategy
from server.server import Server
from simulator.channel import Window
from simulator.run_experiments import run


def storm():
    """Calm for 30 min, rise to 4.2 m over 20 min, then fall."""
    levels = [2.0] * 30 + [2.0 + 0.11 * i for i in range(1, 21)] + [4.2 - 0.05 * i for i in range(1, 21)]
    return [Reading(i * 60, v) for i, v in enumerate(levels)]


def node_with_storm():
    node = OurStrategy()
    for r in storm():
        node.on_reading(r)
    return node, storm()[-1].t_s


def test_every_prefix_is_usable():
    node, now = node_with_storm()
    frames = node.plan_contact(500, now)
    assert protocol.decode(frames[0]).type == PacketType.ALERT
    for k in range(1, len(frames) + 1):
        server = Server()
        for f in frames[:k]:
            assert server.receive(f, now) is not None
        assert any(e.kind == "confirmed" and e.level_m >= 4.19 for e in server.evidence)


def test_order_is_alert_coarse_fine_background():
    node, now = node_with_storm()
    rank = []
    for p in map(protocol.decode, node.plan_contact(500, now)):
        rank.append({PacketType.ALERT: 0, PacketType.BACKGROUND: 9}.get(p.type, p.layer >> 4))
    assert rank == sorted(rank) and rank[0] == 0 and rank[1] == 1


def test_layers_are_nested_and_coarse_has_peak():
    readings = storm()
    assert simplify(readings, 0.3) <= simplify(readings, 0.1) <= simplify(readings, 0.03)
    coarse = build_layers(readings)[0]
    assert max(cm for _, cm in coarse) == 420


def test_resume_sends_only_what_was_not_acked():
    node, now = node_with_storm()
    server = Server()
    first = node.plan_contact(500, now)
    node.on_ack(server.receive(first[0], now))          # only the alert got through
    second = [protocol.decode(f) for f in node.plan_contact(500, now + 60)]
    assert PacketType.ALERT not in [p.type for p in second]
    assert second[1].payload[4:] == protocol.decode(first[1]).payload[4:]   # same coarse points


def test_stale_ack_is_ignored():
    node, now = node_with_storm()
    server = Server()
    ack = server.receive(node.plan_contact(500, now)[0], now)
    node.plan_contact(500, now + 60)
    node.on_ack(ack)
    assert node.resume.alerts == {}


def test_corrupt_frame_gets_no_ack():
    node, now = node_with_storm()
    frame = bytearray(node.plan_contact(500, now)[0])
    frame[-1] ^= 1
    server = Server()
    assert server.receive(bytes(frame), now) is None and server.rejected == 1


def test_40_byte_window_delivers_the_alert():
    cfg = dataclasses.replace(DEFAULT, packet_loss=0.0, ack_loss=0.0)
    window = Window(0, 0, storm()[-1].t_s, 2.0, 40)
    server, _ = run(OurStrategy, storm(), [window], cfg)
    assert [e.kind for e in server.evidence] == ["confirmed"]
