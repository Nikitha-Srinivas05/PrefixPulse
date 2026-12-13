"""Check whether the builder produces progressive L1/L2/L3 layers
and whether the sensor emits them as CURVE frames.
Run from the extracted ps2 project root:
    python phase2_validation_tests/test_02_l1_l2_l3.py
"""
import sys
from pathlib import Path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import protocol
from common import Reading, PacketType
from config import DEFAULT
from sensor.builder import build_layers
from sensor.node import OurStrategy

# A deliberately non-linear event with small oscillations.
# The oscillations are chosen to exercise the fine simplification levels.
levels = [2.0] * 10 + [
    3.2 + (0.04 if i % 2 else -0.04) + i * 0.02
    for i in range(40)
]
readings = [
    Reading(i * DEFAULT.sample_period_s, level)
    for i, level in enumerate(levels)
]

layers = build_layers(readings)
print("Builder point counts:")
for name, points in zip(("L1 coarse", "L2 medium", "L3 fine"), layers):
    print(f"  {name}: {len(points)} new points")

assert layers[0], "L1 is empty"
assert layers[1], "L2 is empty: this scenario did not exercise medium refinement"
assert layers[2], "L3 is empty: this scenario did not exercise fine refinement"

# Also check the actual frames emitted by OurStrategy.
node = OurStrategy()
for reading in readings:
    node.on_reading(reading)

now = readings[-1].t_s
frames = node.plan_contact(500, now)
curve_layers = []
print("\nFrames emitted by sensor:")
for raw in frames:
    packet = protocol.decode(raw)
    print(
        f"  {packet.type.name:10s} seq={packet.seq:2d} "
        f"layer={(packet.layer >> 4)} chunk={(packet.layer & 0x0F)} "
        f"size={len(raw)}B"
    )
    if packet.type == PacketType.CURVE:
        curve_layers.append(packet.layer >> 4)

present = sorted(set(curve_layers))
print("\nCurve layers present on wire:", present)
assert 1 in present, "No L1 frame emitted"
assert 2 in present, "No L2 frame emitted"
assert 3 in present, "No L3 frame emitted"
print("\nPASS: L1, L2 and L3 were built and emitted.")
