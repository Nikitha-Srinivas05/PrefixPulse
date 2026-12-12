import dataclasses
import protocol
from config import DEFAULT
from simulator.baselines import BASELINES, FifoStrategy
from simulator.channel import generate_windows, deliver
from simulator.generator import generate_scenario


def test_same_seed_same_data_across_intervals():
    fine, t1 = generate_scenario(3, dataclasses.replace(DEFAULT, sample_period_s=10))
    base, t2 = generate_scenario(3)
    assert t1.curve == t2.curve and base == fine[::6]


def test_windows_are_repeatable_and_capacity_cuts():
    w = list(generate_windows(1, 259200, 100))
    assert w == list(generate_windows(1, 259200, 100))
    cfg = dataclasses.replace(DEFAULT, packet_loss=0.0)
    arrived, used = deliver([bytes(28)] * 50, w[0], cfg)
    assert len(arrived) == w[0].capacity_bytes // 28 and used <= w[0].capacity_bytes


def test_baseline_frames_are_valid():
    readings, _ = generate_scenario(2)
    for cls in BASELINES:
        s = cls()
        for r in readings:
            s.on_reading(r)
        frames = s.plan_contact(DEFAULT.plan_limit_bytes, readings[-1].t_s)
        assert frames and sum(map(len, frames)) <= DEFAULT.plan_limit_bytes
        for f in frames:
            assert len(f) <= 50 and protocol.decode_curve(protocol.decode(f).payload)


def test_ack_removes_only_acked():
    readings, _ = generate_scenario(2)
    s = FifoStrategy()
    for r in readings[:20]:
        s.on_reading(r)
    s.plan_contact(500, readings[19].t_s)
    s.on_ack(protocol.encode_ack(1, s.contact, [0]))
    assert list(s.buffer) == readings[4:20]
