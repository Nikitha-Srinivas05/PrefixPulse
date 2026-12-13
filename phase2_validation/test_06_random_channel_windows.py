"""Find a reproducible random communication window that cuts off a queued prefix.
Run from the extracted ps2 project root:
    python phase2_validation_tests/test_06_random_channel_windows.py
"""
import sys
from pathlib import Path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from dataclasses import replace
import protocol
from config import DEFAULT
from sensor.node import OurStrategy
from simulator.channel import generate_windows, deliver
from tests.test_end_to_end import storm

cfg = replace(DEFAULT, packet_loss=0.0, ack_loss=0.0)
node = OurStrategy(cfg)
readings = storm()
for reading in readings:
    node.on_reading(reading)

frames = node.plan_contact(cfg.plan_limit_bytes, readings[-1].t_s)
total_bytes = sum(map(len, frames))
print("Queued frame sizes:", [len(f) for f in frames])
print("Total queued bytes:", total_bytes)

# Windows are generated stochastically from a fixed seed. The fixed seed
# makes this test repeatable while still exercising the random window model.
windows = generate_windows(seed=0, horizon_s=24 * 3600, budget_bytes=60, cfg=cfg)

for window in windows:
    if len(frames[0]) <= window.capacity_bytes < total_bytes:
        arrived, used = deliver(frames, window, cfg)
        print(f"\nSelected random window #{window.index}")
        print(f"  start: {window.start_s}s")
        print(f"  duration: {window.duration_s:.2f}s")
        print(f"  channel capacity: {window.capacity_bytes}B")
        print(f"  bytes used: {used}B")
        print(f"  complete frames delivered: {len(arrived)}")
        for raw in arrived:
            p = protocol.decode(raw)
            print(f"    {p.type.name} seq={p.seq} size={len(raw)}B")
        assert len(arrived) < len(frames)
        assert arrived, "Expected at least the first complete frame to fit"
        print("\nPASS: a generated random window delivered a prefix and cut off the remaining queue.")
        break
else:
    raise SystemExit(
        "No suitable partial-prefix window found for this seed and budget. "
        "Try another seed or mean budget."
    )
