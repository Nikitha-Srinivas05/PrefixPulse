# PS2 Short Window (Team Null Pointers)

A simulation of a sensor with short, unpredictable connection windows. It sends the most
important data first, so whatever gets through is useful.

## Setup
Run these from the project root.

    python -m venv .venv
    source .venv/bin/activate        # Windows: .venv\Scripts\activate
    pip install -r requirements.txt -r dashboard/requirements.txt

## Live dashboard
    python -m uvicorn dashboard.app:app

Open http://127.0.0.1:8000. Press Start, pick a sensor, replay its last frame,
then run the policy comparison.

## Tests
    python -m pytest -q

## Experiments
Results are written to `results/`, which is not committed.

    python -m simulator.run_experiments
    python -m simulator.rdo_check
    python -m simulator.prefix_test
    python -m simulator.sweeps             # then again with --report
    python -m simulator.challenger
    python -m simulator.compare_security
    python -m simulator.multi
    python -m evaluation.scenarios
    python -m evaluation.evaluate          # rerun until complete
    python -m evaluation.report
    python -m evaluation.trace

## GitHub Pages
Pushing to `main` publishes the full dashboard, with the simulator running in the visitor's
browser (set Pages source to "GitHub Actions"). The site also has `animation.html`
(single sensor) and `security.html` (report). The first load downloads Python, so it takes a while.

To build it locally (needs Node.js):

    python -m viz.build_site
    cd dashboard/web && npm ci && npm run build -- --mode pages && cd ../..
    python -m http.server -d site

If you change the frontend, also run `npm run build` in `dashboard/web` and commit `dist/`.

## Layout
    config.py common.py protocol.py   shared code
    sensor/ server/ security/         the system
    simulator/ evaluation/            experiments
    dashboard/                        web app (server and browser versions)
    viz/                              animation and static site
    tests/ validation/                checks

## Limits
All results are simulated, with untuned parameters. Nothing has been tested on real
LoRaWAN hardware.
