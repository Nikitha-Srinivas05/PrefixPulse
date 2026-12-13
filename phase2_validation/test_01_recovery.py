"""Check whether a confirmed event transitions to CLOSED after sustained recovery.
Run from the extracted ps2 project root:
    python phase2_validation_tests/test_01_recovery.py
"""
import sys
from pathlib import Path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from common import Reading, EventStatus
from sensor.detector import EventDetector
from config import DEFAULT

detector = EventDetector(DEFAULT)
readings = []

# Calm baseline, then a sustained rise sufficient to confirm an event.
levels = [2.0] * 10 + [3.2] * 10

# Remain below the recovery threshold (DEFAULT.recovery_level_m = 2.8 m)
# for longer than quiet_s (DEFAULT.quiet_s = 900 seconds).
levels += [2.5] * 20

transitions = []
for i, level in enumerate(levels):
    t = i * DEFAULT.sample_period_s
    changed = detector.update(Reading(t, level))
    for event in changed:
        transitions.append((t, event.status.value, event.peak_level_m, event.end_t_s))
        print(
            f"t={t:4d}s | status={event.status.value:9s} | "
            f"peak={event.peak_level_m:.2f}m | end={event.end_t_s}"
        )

print("\nRecovery settings:")
print(f"  recovery threshold = {DEFAULT.recovery_level_m:.2f} m")
print(f"  quiet duration    = {DEFAULT.quiet_s} s")

if detector.current is None and detector.last_closed is not None:
    print("\nPASS: detector closed the event after sustained recovery.")
    print(f"Closed at t={detector.last_closed.end_t_s}s")
else:
    status = detector.current.status.value if detector.current else "no current event"
    raise SystemExit(
        f"\nFAIL: event did not close. Current state: {status}. "
        "Inspect detector thresholds and recovery timing."
    )
