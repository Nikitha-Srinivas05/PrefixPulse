"""Check retransmission/resume across two contacts after an interruption.
Run from the extracted ps2 project root:
    python phase2_validation_tests/test_04_interruption_resume.py
"""
import sys
from pathlib import Path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from dataclasses import replace
import protocol
from common import PacketType
from config import DEFAULT
from sensor.node import OurStrategy
from server.server import Server
from simulator.channel import Window, deliver
from tests.test_end_to_end import storm

cfg = replace(DEFAULT, packet_loss=0.0, ack_loss=0.0)
node = OurStrategy(cfg)
server = Server(cfg)
readings = storm()

for reading in readings:
    node.on_reading(reading)
now = readings[-1].t_s

# Contact 1: channel only has enough capacity for the first frame (the alert).
first_plan = node.plan_contact(cfg.plan_limit_bytes, now)
first_window = Window(0, 77, now, 2.0, len(first_plan[0]))
arrived1, _ = deliver(first_plan, first_window, cfg)
assert len(arrived1) == 1

ack1 = server.receive(arrived1[0], now)
assert ack1 is not None
node.on_ack(ack1)

print("Contact 1:")
print("  delivered:", protocol.decode(arrived1[0]).type.name)
print("  server has confirmed alert:", bool(server.alerts))

# Contact 2: unacknowledged curve/background information should be offered again.
second_plan = node.plan_contact(cfg.plan_limit_bytes, now + 60)
second_packets = [protocol.decode(f) for f in second_plan]
second_types = [p.type for p in second_packets]

print("\nContact 2 planned frames:")
for p in second_packets:
    print(f"  {p.type.name}, seq={p.seq}, layer={p.layer >> 4}")

assert PacketType.ALERT not in second_types, "ACKed alert should not be retransmitted"
assert PacketType.CURVE in second_types, "Unacknowledged curve should be offered again"

# Deliver contact 2 completely and ACK each received frame.
for raw in second_plan:
    ack = server.receive(raw, now + 60)
    if ack:
        node.on_ack(ack)

print("\nServer event points after contact 2:", server.event_points)
print("\nPASS: ACKed alert was not repeated; unacknowledged curve was resumed.")
