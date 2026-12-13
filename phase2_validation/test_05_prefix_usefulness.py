"""Inspect what the server knows after each successive frame prefix.
Run from the extracted ps2 project root:
    python phase2_validation_tests/test_05_prefix_usefulness.py
"""
import sys
from pathlib import Path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import protocol
from common import PacketType
from sensor.node import OurStrategy
from server.server import Server
from tests.test_end_to_end import storm

node = OurStrategy()
readings = storm()
for reading in readings:
    node.on_reading(reading)

now = readings[-1].t_s
frames = node.plan_contact(500, now)

print("Frame sequence:")
for i, raw in enumerate(frames, start=1):
    p = protocol.decode(raw)
    print(f"  {i}. {p.type.name}, layer={p.layer >> 4}, size={len(raw)}B")

for k in range(1, len(frames) + 1):
    server = Server()
    for raw in frames[:k]:
        server.receive(raw, now)

    confirmed = [
        e for e in server.evidence
        if e.kind == "confirmed" and e.level_m >= 4.19
    ]
    event_points = server.event_points.get(1, {})
    print(
        f"\nPrefix {k}/{len(frames)}:"
        f"\n  confirmed peak evidence: {len(confirmed) > 0}"
        f"\n  reconstructed event points: {len(event_points)}"
    )

    assert confirmed, f"Prefix {k} lost the confirmed alert evidence"

    if k >= 2:
        assert event_points, (
            f"Prefix {k} should contain event-curve points after the CURVE frame"
        )

print(
    "\nPASS: the alert is useful in the first prefix, and the curve becomes "
    "available when its frame arrives. This test checks this scenario's "
    "prefixes; it is not a universal proof for every possible packet sequence."
)
