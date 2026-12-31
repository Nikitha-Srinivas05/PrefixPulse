"""One 3-day run, twice: clean, then with attackers, restarts and a key change.
The gateway must end up holding exactly the same data, with every hostile input rejected.
    python -m simulator.attack_run"""
import tempfile
from collections import Counter
from pathlib import Path

from config import DEFAULT as cfg
from security.endpoints import SecureGateway, SecureSensor
from security.keys import new_key
from sensor.node import AdaptiveStrategy
from server.server import Server
from simulator.channel import ack_survives, generate_windows, transmit
from simulator.generator import HORIZON_S, generate_scenario

RESTART_EVERY = 4


def run(hostile: bool, seed: int = 3, budget: int = 150):
    key, storage, rotated = new_key(), new_key(), new_key()
    readings, _ = generate_scenario(seed, cfg)
    log, tried, blocked = [], Counter(), Counter()
    with tempfile.TemporaryDirectory() as tmp:
        paths = str(Path(tmp) / "sensor.state"), str(Path(tmp) / "gateway.state")
        keep = paths if hostile else (None, None)
        sensor = SecureSensor(AdaptiveStrategy(cfg), key, keep[0], hostile, storage)
        gateway = SecureGateway(Server(cfg), {1: key}, keep[1], hostile, storage)
        i, old_frame, old_ack = 0, None, None
        windows = list(generate_windows(seed, HORIZON_S, budget, cfg))
        for n, w in enumerate(windows):
            while i < len(readings) and readings[i].t_s <= w.start_s:
                sensor.on_reading(readings[i])
                i += 1
            notes = []
            if hostile and n == len(windows) // 2:
                gateway.stage_key(1, rotated)
                sensor.install_key(rotated)
                notes.append("key changed")
            frames = sensor.plan_contact(cfg.plan_limit_bytes, w.start_s)
            _, arrived, _ = transmit(frames, w, cfg)

            def attack(name, rejected):
                tried[name] += 1
                blocked[name] += rejected

            ack = None
            for k in arrived:
                if hostile:
                    bad = bytearray(frames[k])
                    bad[len(bad) // 2] ^= 1
                    attack("altered message", gateway.receive(bytes(bad), w.start_s) is None)
                ack = gateway.receive(frames[k], w.start_s) or ack
                if hostile:
                    attack("replayed message", gateway.receive(frames[k], w.start_s) is None)
            if hostile:
                if old_frame:
                    attack("old message sent again", gateway.receive(old_frame, w.start_s) is None)
                fake = SecureSensor(AdaptiveStrategy(cfg), new_key())
                for r in readings[:i][-30:]:
                    fake.on_reading(r)
                for f in fake.plan_contact(cfg.plan_limit_bytes, w.start_s)[:1]:
                    attack("fake sensor", gateway.receive(f, w.start_s) is None)
                if ack:
                    forged = ack[:-1] + bytes([ack[-1] ^ 1])
                    attack("forged ACK", not sensor.on_ack(forged))
                if old_ack:
                    attack("replayed ACK", not sensor.on_ack(old_ack))
            if ack and ack_survives(w, cfg):
                sensor.on_ack(ack)
                old_ack = ack
            old_frame = frames[arrived[0]] if arrived else old_frame
            if hostile and n % RESTART_EVERY == RESTART_EVERY - 1:
                sensor = SecureSensor(AdaptiveStrategy(cfg), key, paths[0], storage_key=storage)
                gateway = SecureGateway(Server(cfg), {1: key}, paths[1], storage_key=storage)
                notes.append("both restarted")
            view = gateway.server
            log.append(dict(hour=round(w.start_s / 3600, 1), sent=len(frames), arrived=len(arrived),
                            points=len(view.points), events=len(view.alerts), notes=notes))
        final = (dict(gateway.server.points),
                 {e: a[0] for e, a in gateway.server.alerts.items()})
    return dict(final=final, log=log, tried=dict(tried), blocked=dict(blocked))


def main():
    clean, hostile = run(False), run(True)
    for name, n in hostile["tried"].items():
        print(f"{name:<24} tried {n:>4}  blocked {hostile['blocked'][name]:>4}")
    print("restarts:", sum("both restarted" in r["notes"] for r in hostile["log"]))
    print("gateway data identical to the clean run:", clean["final"] == hostile["final"])


if __name__ == "__main__":
    main()
