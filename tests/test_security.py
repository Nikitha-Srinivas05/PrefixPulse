import pytest

from common import Reading
from config import DEFAULT
from security import crypto
from security.endpoints import SecureGateway, SecureSensor
from security.keys import new_key
from security.state import StateError
from sensor.node import AdaptiveStrategy
from server.server import Server

KEY = new_key()


def feed(sensor):
    for i in range(60):
        sensor.on_reading(Reading(i * 60, 2.0 + i * 0.05))


STORE = new_key()


def pair(tmp_path=None):
    s = str(tmp_path / "s.state.json") if tmp_path else None
    g = str(tmp_path / "g.state.json") if tmp_path else None
    sensor = SecureSensor(AdaptiveStrategy(), KEY, s, bool(s), STORE)
    gateway = SecureGateway(Server(), {1: KEY}, g, bool(g), STORE)
    feed(sensor)
    return sensor, gateway


def load(tmp_path):
    return (SecureSensor(AdaptiveStrategy(), KEY, str(tmp_path / "s.state.json"), storage_key=STORE),
            SecureGateway(Server(), {1: KEY}, str(tmp_path / "g.state.json"), storage_key=STORE))


def test_round_trip_and_sizes():
    sensor, gateway = pair()
    frames = sensor.plan_contact(500, 3600)
    acks = [gateway.receive(f, 3600) for f in frames]
    assert max(map(len, frames)) <= DEFAULT.secure_max_frame_bytes
    assert sensor.on_ack(acks[-1])
    assert sensor.node.resume.alerts and not gateway.events


def test_payload_is_not_readable():
    plain, secure = AdaptiveStrategy(), SecureSensor(AdaptiveStrategy(), KEY)
    feed(plain), feed(secure)
    a, b = plain.plan_contact(500, 3600)[0], secure.plan_contact(500, 3600)[0]
    assert a[6:-2] not in b


def test_any_flipped_bit_is_rejected():
    sensor, gateway = pair()
    frame = sensor.plan_contact(500, 3600)[0]
    for i in range(len(frame) * 8):
        bad = bytearray(frame)
        bad[i // 8] ^= 1 << (i % 8)
        assert gateway.receive(bytes(bad), 3600) is None
    assert not gateway.server.alerts
    assert gateway.receive(frame, 3600)          # forgeries did not use up the counter


def test_replay_unknown_device_and_wrong_key():
    sensor, gateway = pair()
    frame = sensor.plan_contact(500, 3600)[0]
    assert gateway.receive(frame, 3600)
    assert gateway.receive(frame, 7200) is None
    stranger = SecureSensor(AdaptiveStrategy(device_id=9), new_key())
    impostor = SecureSensor(AdaptiveStrategy(), new_key())
    for other in (stranger, impostor):
        feed(other)
        assert gateway.receive(other.plan_contact(500, 3600)[0], 3600) is None
    assert [e[2] for e in gateway.events] == ["replay", "unknown device", "authentication failed"]


def test_forged_and_replayed_acks_are_ignored():
    sensor, gateway = pair()
    ack = [gateway.receive(f, 3600) for f in sensor.plan_contact(500, 3600)][-1]
    assert not sensor.on_ack(ack[:-1] + bytes([ack[-1] ^ 1]))
    assert not sensor.node.resume.alerts
    assert sensor.on_ack(ack)
    assert not sensor.on_ack(ack)


def test_restart_keeps_delivery_progress_and_replay_protection(tmp_path):
    sensor, gateway = pair(tmp_path)
    frames = sensor.plan_contact(500, 3600)
    ack = [gateway.receive(f, 3600) for f in frames][-1]
    assert sensor.on_ack(ack)
    before = (sensor.counter, sensor.node.resume.alerts, sensor.node.resume.points,
              gateway.server.points, gateway.server.view(1))
    sensor, gateway = load(tmp_path)
    assert before == (sensor.counter, sensor.node.resume.alerts, sensor.node.resume.points,
                      gateway.server.points, gateway.server.view(1))
    assert gateway.receive(frames[0], 7200) is None
    assert not sensor.on_ack(ack)


def test_restart_before_the_ack_arrives(tmp_path):
    sensor, gateway = pair(tmp_path)
    ack = [gateway.receive(f, 3600) for f in sensor.plan_contact(500, 3600)][-1]
    sensor, gateway = load(tmp_path)
    assert sensor.on_ack(ack)                     # in-flight frames were saved
    assert sensor.node.resume.alerts


def test_missing_altered_or_reset_state_is_refused(tmp_path):
    with pytest.raises(StateError):
        SecureSensor(AdaptiveStrategy(), KEY, str(tmp_path / "none"), storage_key=STORE)
    pair(tmp_path)
    with pytest.raises(StateError):
        SecureSensor(AdaptiveStrategy(), KEY, str(tmp_path / "s.state.json"), True, STORE)
    path = tmp_path / "s.state.json"
    path.write_bytes(path.read_bytes()[:-1] + b"x")
    with pytest.raises(StateError):
        load(tmp_path)


def test_key_rotation(tmp_path):
    sensor, gateway = pair(tmp_path)
    old = sensor.plan_contact(500, 3600)[0]
    assert gateway.receive(old, 3600)
    new = new_key()
    gateway.stage_key(1, new)
    still_old = sensor.plan_contact(500, 3700)[0]
    assert gateway.receive(still_old, 3700)        # old key works until the new one is seen
    held_back = sensor.plan_contact(500, 3800)[0]
    sensor.install_key(new)
    ack = gateway.receive(sensor.plan_contact(500, 3900)[0], 3900)
    assert sensor.on_ack(ack)
    assert gateway.receive(held_back, 4000) is None
    sensor, gateway = load(tmp_path)               # the new key survives a restart
    assert gateway.receive(sensor.plan_contact(500, 4100)[0], 4100)


def test_two_devices_do_not_mix_and_cannot_share_a_server():
    keys = {1: new_key(), 2: new_key()}
    with pytest.raises(ValueError):
        SecureGateway(Server(), keys)
    gateway = SecureGateway({d: Server() for d in keys}, keys)
    for d, key in keys.items():
        sensor = SecureSensor(AdaptiveStrategy(device_id=d), key)
        feed(sensor)
        assert sensor.on_ack(gateway.receive(sensor.plan_contact(500, 3600)[0], 3600))
    assert gateway.servers[1].alerts and gateway.servers[2].alerts
