"""Delivery with and without the secure envelope, same scenarios, windows and loss draws.
    python -m simulator.compare_security [--seeds 20]"""
import argparse
import csv
import hashlib
import os

from config import DEFAULT as cfg
from security.endpoints import SecureGateway, SecureSensor
from sensor.node import AdaptiveStrategy
from server.server import Server
from simulator.channel import ack_survives, generate_windows, transmit
from simulator.generator import HORIZON_S, generate_scenario
from simulator.metrics import warning_metrics


def run(budget, seeds, secure):
    critical = got = events = warned = points = sent_bytes = 0
    for seed in range(seeds):
        readings, truth = generate_scenario(seed, cfg)
        server = Server(cfg)
        sensor, gateway, i = AdaptiveStrategy(cfg), server, 0
        if secure:
            key = hashlib.sha256(f"sim-{seed}".encode()).digest()[:16]   # simulation only
            sensor = SecureSensor(sensor, key)
            gateway = SecureGateway(server, {1: key})
        for w in generate_windows(seed, HORIZON_S, budget, cfg):
            while i < len(readings) and readings[i].t_s <= w.start_s:
                sensor.on_reading(readings[i])
                i += 1
            frames = sensor.plan_contact(cfg.plan_limit_bytes, w.start_s)
            _, arrived, used = transmit(frames, w, cfg)
            sent_bytes += used
            ack = None
            for n in arrived:
                ack = gateway.receive(frames[n], w.start_s) or ack
            if ack and ack_survives(w, cfg):
                sensor.on_ack(ack)
        points += len(server.points)
        for true in truth.events:
            one = type(truth)(truth.step_s, truth.curve, [true])
            hit = bool(warning_metrics(server.evidence, one)["delivered"])
            events, warned = events + 1, warned + hit
            if true.peak_m >= cfg.l_crit:
                critical, got = critical + 1, got + hit
    return (100 * got / critical, 100 * warned / events, points / seeds, sent_bytes / seeds)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=cfg.n_seeds)
    seeds = ap.parse_args().seeds
    print("budget_B  mode    critical%  events%  points/run  uplink_B/run")
    rows = [("budget_B", "mode", "critical_pct", "events_pct", "points_per_run", "uplink_B_per_run")]
    for budget in cfg.budgets:
        for secure in (False, True):
            c, e, p, b = run(budget, seeds, secure)
            print(f"{budget:>8}  {'secure' if secure else 'plain':<6} {c:>9.1f} {e:>8.1f} "
                  f"{p:>11.1f} {b:>13.0f}", flush=True)
            rows.append((budget, "secure" if secure else "plain", round(c, 1), round(e, 1),
                         round(p, 1), round(b)))
    os.makedirs("results/security", exist_ok=True)
    with open("results/security/cost.csv", "w", newline="") as f:
        csv.writer(f).writerows(rows)


if __name__ == "__main__":
    main()
