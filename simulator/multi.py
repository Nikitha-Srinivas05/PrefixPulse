"""Several sensors sharing one contact window.
    python -m simulator.multi [--seeds 20]

Sensors cannot hear each other, so someone has to decide who sends:
  own_turn     each window belongs to one sensor in rotation (no coordination needed)
  round_robin  the gateway grants one frame per sensor in turn
  priority     the gateway grants by class (alert, coarse, fine, background), then least served;
               a sensor unheard for STARVE windows is lifted to the coarse class
For the two granted policies each sensor with data first spends REQUEST_B bytes of the window
asking for a turn. That request and the grant are modelled as a byte cost and an instant
decision; they are NOT implemented as protocol messages."""
import argparse
import csv
import hashlib
import os
import random
from statistics import median

from common import PacketType
from config import DEFAULT as cfg
from security.endpoints import SecureGateway, SecureSensor
from sensor.node import AdaptiveStrategy
from server.server import Server
from simulator.generator import HORIZON_S, generate_scenario
from simulator.channel import generate_windows
from simulator.metrics import warning_metrics

POLICIES = ("own_turn", "round_robin", "priority")
REQUEST_B = 14          # device 1 + counter 4 + class 1 + tag 8
STARVE = 3


def frame_class(frame: bytes) -> int:
    kind, layer = PacketType(frame[0] >> 4), (frame[5] & 0x7F) >> 4
    if kind == PacketType.ALERT:
        return 0
    if kind == PacketType.DEGRADATION or (kind == PacketType.CURVE and layer == 1):
        return 1
    return 2 if kind == PacketType.CURVE else 3


def schedule(policy, queues, capacity, served, waited, turn):
    """[(device, frame)] carried by this window, in order. A frame that does not fit ends it."""
    queues = {d: list(q) for d, q in queues.items() if q}
    used = 0 if policy == "own_turn" else REQUEST_B * len(queues)
    if policy == "own_turn":
        queues = {turn: queues[turn]} if turn in queues else {}
    out, granted = [], dict.fromkeys(queues, 0)
    while queues:
        if policy == "priority":
            def rank(d):
                c = frame_class(queues[d][0])
                if waited[d] >= STARVE and not granted[d]:
                    c = min(c, 1)
                return c, served[d] + granted[d], d
            d = min(queues, key=rank)
        else:                                   # fewest frames granted so far in this window
            ids = sorted(served)
            d = min(queues, key=lambda x: (granted[x], (ids.index(x) - ids.index(turn)) % len(ids)))
        frame = queues[d].pop(0)
        if used + len(frame) > capacity:
            break
        used += len(frame)
        granted[d] += len(frame)
        out.append((d, frame))
        if not queues[d]:
            del queues[d]
    return out


def jain(values):
    total = sum(values)
    return total * total / (len(values) * sum(v * v for v in values)) if total else 0.0


def run(policy, n, budget, seeds, detail=False):
    ids = list(range(1, n + 1))
    crit, hit = dict.fromkeys(ids, 0), dict.fromkeys(ids, 0)
    delays, fairness = [], []
    longest, starved = dict.fromkeys(ids, 0), dict.fromkeys(ids, 0)
    for seed in range(seeds):
        data = {d: generate_scenario(seed * 100 + d, cfg) for d in ids}
        keys = {d: hashlib.sha256(f"sim-{seed}-{d}".encode()).digest()[:16] for d in ids}
        sensors = {d: SecureSensor(AdaptiveStrategy(cfg, device_id=d), keys[d]) for d in ids}
        gateway = SecureGateway({d: Server(cfg) for d in ids}, keys)
        index, served, waited = dict.fromkeys(ids, 0), dict.fromkeys(ids, 0), dict.fromkeys(ids, 0)
        for w in generate_windows(seed, HORIZON_S, budget, cfg):
            queues = {}
            for d in ids:
                readings = data[d][0]
                while index[d] < len(readings) and readings[index[d]].t_s <= w.start_s:
                    sensors[d].on_reading(readings[index[d]])
                    index[d] += 1
                queues[d] = sensors[d].plan_contact(cfg.plan_limit_bytes, w.start_s)
            acks, heard = {}, set()
            rngs = {d: random.Random(f"loss-{seed}-{w.index}-{d}") for d in ids}
            for d, frame in schedule(policy, queues, w.capacity_bytes, served, waited,
                                     ids[w.index % n]):
                served[d] += len(frame)
                heard.add(d)
                if rngs[d].random() >= cfg.packet_loss:
                    acks[d] = gateway.receive(frame, w.start_s) or acks.get(d)
            for d in ids:
                waited[d] = 0 if d in heard else waited[d] + 1
                longest[d] = max(longest[d], waited[d])
                starved[d] += waited[d] == STARVE
                if acks.get(d) and random.Random(f"ack-{seed}-{w.index}-{d}").random() >= cfg.ack_loss:
                    sensors[d].on_ack(acks[d])
        for d in ids:
            truth = data[d][1]
            for true in truth.events:
                if true.peak_m >= cfg.l_crit:
                    one = type(truth)(truth.step_s, truth.curve, [true])
                    m = warning_metrics(gateway.servers[d].evidence, one)
                    crit[d] += 1
                    hit[d] += bool(m["delivered"])
                    delays += [x for x in m["delays"] if x is not None]
        fairness.append(jain([len(gateway.servers[d].points) for d in ids]))
    extra = dict(per_sensor=[dict(id=d, critical_pct=round(100 * hit[d] / crit[d], 1) if crit[d] else None,
                                  longest_wait=longest[d], starved=starved[d]) for d in ids]) if detail else {}
    return dict(**extra, policy=policy, sensors=n, budget_B=budget,
                critical_pct=round(100 * sum(hit.values()) / sum(crit.values()), 1),
                worst_sensor_pct=round(min(100 * hit[d] / crit[d] for d in ids if crit[d]), 1),
                delay_median_min=round(median(delays) / 60, 1) if delays else None,
                fairness=round(sum(fairness) / len(fairness), 3))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=50)
    seeds = ap.parse_args().seeds
    rows = []
    for budget in (100, 300):
        for n in (1, 3, 5):
            for policy in POLICIES:
                rows.append(run(policy, n, budget, seeds))
                print(rows[-1], flush=True)
    os.makedirs("results/security", exist_ok=True)
    with open("results/security/multi.csv", "w", newline="") as f:
        out = csv.DictWriter(f, fieldnames=list(rows[0]))
        out.writeheader()
        out.writerows(rows)


if __name__ == "__main__":
    main()
