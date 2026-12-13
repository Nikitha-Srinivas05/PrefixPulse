# PS2 Short Window (Team Null Pointers)

Simulation of event-anchored, prefix-useful delivery for a sensor with short, unpredictable
connection windows.

- `docs/PHASE1.md`: what Phase 1 does, what it does not, and how to check it
- `docs/PHASE3.md`: adaptive ordering, ACK and resume, measured results
- `docs/PHASE4.md`: gateway stages, safe degradation, metrics, prefix matrix, sweeps, limits
- `docs/BUILD_GUIDE.md` (and `.pdf`): architecture, decisions, algorithms, roadmap

## Setup
    python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
    pip install -r requirements.txt
    python -m pytest -q                                   # must pass before any commit

## Run
    python -m simulator.run_experiments        # table and plots in results/ (--seeds 20 is quick)
    python -m simulator.rdo_check              # fine-layer ordering test
    python -m simulator.prefix_test            # cut-off matrix and all-cut-points test
    python -m simulator.sweeps                 # 200-seed sensitivity runs (then --report)
    python -m simulator.challenger             # experimental crossing-time ranking
    python -m simulator.demo_phase1            # one seed: detector output and baselines
    python -m simulator.compare_persistence    # time-window vs consecutive rule, 200 seeds

## Layout
    config.py  common.py  protocol.py       shared contract
    sensor/    detector builder scheduler resume node retention
    server/    server
    simulator/ generator channel baselines metrics compare_persistence run_experiments
    tests/

## Rules
- Priority: alert, coarse, fine, background. Fairness never moves background ahead of fine.
- The sender never knows window capacity.
- All times are seconds (`_s`). Slope is metres per minute.
- Every number in `config.py` is a placeholder to tune, not a measurement.
- Results hold under simulated conditions, not on real LoRaWAN hardware.
