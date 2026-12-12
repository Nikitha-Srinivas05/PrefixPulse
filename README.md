# PS2 Short Window (Team Null Pointers)

Simulation of event-anchored, prefix-useful delivery for a sensor with short, unpredictable
connection windows. See the Build Guide doc for the full spec.

## Setup
    python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
    pip install -r requirements.txt
    python -m pytest -q                                   # must pass before any commit

## Layout
    config.py  common.py  protocol.py       frozen contract (Phase 0)
    sensor/    detector builder scheduler retention resume
    server/    server (decode, dedupe, reconstruct, alert, ACK)
    simulator/ generator channel baselines metrics run_experiments
    tests/

## Time
All timestamps and durations are in seconds (names end in `_s`). Baseline sampling is 60 s.
For sensitivity tests: `dataclasses.replace(DEFAULT, sample_period_s=10)` (also 30, 300).
Slope is a rate and stays in metres per minute: `(dlevel_m / dt_s) * 60`.

## Rules
- Change config.py freely (tune). Change common.py or protocol.py only after telling your teammate.
- Commit at least hourly. Run pytest before committing.
- Every number in config.py is a placeholder to tune, not a measurement.
- Results hold under simulated conditions, not on real LoRaWAN hardware.
