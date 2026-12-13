# PS2 Short Window (Team Null Pointers)

Simulation of event-anchored, prefix-useful delivery for a sensor with short, unpredictable
connection windows.

- `docs/PHASE1.md`: what Phase 1 does, what it does not, and how to check it
- `docs/PHASE3.md`: adaptive ordering, ACK and resume, measured results
- `docs/PHASE4.md`: gateway stages, safe degradation, metrics, prefix matrix, sweeps, limits
- `docs/PHASE6.md`: end-to-end validation, baselines, 200-seed statistics, fixes, limits
- `docs/BUILD_GUIDE.md` (and `.pdf`): architecture, decisions, algorithms, roadmap

## Setup
    python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
    pip install -r requirements.txt
    python -m pytest -q                                   # must pass before any commit

## Demo
    python -m demo.build      # writes demo/demo.html; open it in a browser
Script and Q&A: `docs/DEMO.md`.

## Run
    python -m simulator.run_experiments        # table and plots in results/ (--seeds 20 is quick)
    python -m simulator.rdo_check              # fine-layer ordering test
    python -m simulator.prefix_test            # cut-off matrix and all-cut-points test
    python -m simulator.sweeps                 # 200-seed sensitivity runs (then --report)
    python -m simulator.challenger             # experimental crossing-time ranking
    python -m simulator.demo_phase1            # one seed: detector output and baselines
    python -m simulator.compare_persistence    # time-window vs consecutive rule, 200 seeds

## Final validation (Phase 6)
    python -m phase6.scenarios
    python -m phase6.evaluate     # then: python -m phase6.report
    python -m phase6.trace

## Layout
    config.py  common.py  protocol.py       shared contract
    sensor/    detector builder scheduler resume node retention
    server/    server
    simulator/ generator channel baselines metrics compare_persistence run_experiments
    phase6/    metrics evaluate report scenarios trace
    tests/

## Rules
- Priority: alert, coarse, fine, background. Fairness never moves background ahead of fine.
- The sender never knows window capacity.
- All times are seconds (`_s`). Slope is metres per minute.
- Every number in `config.py` is a placeholder to tune, not a measurement.
- Results hold under simulated conditions, not on real LoRaWAN hardware.

## Animation (Phase 7)
    python -m viz.record            # build viz/demo.html (offline; open in a browser)
    python -m viz.record --serve    # http://localhost:8000, adds window/loss/peak controls that rerun the simulator
The recorder only observes `simulate()`. Each recording asserts that its gateway points and byte total match the run.
Runs use a fixed synthetic flood with seeded loss; random seeds are not selectable in the UI. Screenshots are not included.

The dashboard UI is built on the Tabler template and Chart.js (both MIT, in `viz/vendor/`).

## Deploy (static, no server)
    python -m viz.build_site    # writes site/ for GitHub Pages or Cloudflare Pages
Pushing to `main` on GitHub deploys it through `.github/workflows/pages.yml` (set Pages source to "GitHub Actions").
