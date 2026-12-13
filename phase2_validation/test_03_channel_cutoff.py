"""Check that the channel delivers only complete frames that fit.
Run from the extracted ps2 project root:
    python phase2_validation_tests/test_03_channel_cutoff.py
"""
import sys
from pathlib import Path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from dataclasses import replace
import protocol
from config import DEFAULT
from sensor.node import OurStrategy
from server.server import Server
from simulator.channel import Window, deliver
from tests.test_end_to_end import storm

cfg = replace(DEFAULT, packet_loss=0.0, ack_loss=0.0)
node = OurStrategy(cfg)
server = Server(cfg)

for reading in storm():
    node.on_reading(reading)

now = storm()[-1].t_s
frames = node.plan_contact(cfg.plan_limit_bytes, now)
assert len(frames) >= 2, "Need at least two queued frames for this test"

# Capacity is deliberately enough for frame 1 but not frame 1 + frame 2.
capacity = len(frames[0])
window = Window(index=0, seed=123, start_s=now, duration_s=2.0,
                capacity_bytes=capacity)

arrived, used = deliver(frames, window, cfg)

print(f"Channel capacity: {capacity} bytes")
print(f"Bytes used:       {used}")
print(f"Frames queued:    {len(frames)}")
print(f"Frames delivered: {len(arrived)}")

for raw in arrived:
    packet = protocol.decode(raw)
    print(f"  delivered {packet.type.name}, seq={packet.seq}, {len(raw)}B")

assert len(arrived) == 1, (
    "Expected exactly the first complete frame to fit. "
    "Check frame sizes and test capacity."
)
assert protocol.decode(arrived[0]).type.name == "ALERT"
print("\nPASS: channel delivered the complete alert and stopped before the next frame.")
