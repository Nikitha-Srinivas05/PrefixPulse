# Phase 6: integration, evaluation and final validation

Everything here is simulated: one sensor, one gateway, synthetic water levels, untuned thresholds.
It says nothing about real LoRaWAN links or real sensors.

## Reproduce
    python -m pytest -q
    python -m phase6.scenarios                       # 8 scenarios + 2 traces
    python -m phase6.evaluate --max-seconds 280      # rerun until 'complete' (13,600 runs, about 20 min)
    python -m phase6.report                          # statistics, tables, 8 charts
    python -m phase6.trace --seed 3 --budget 60      # replayable JSONL event record

Delete `results/phase6/raw.csv` first for a fresh evaluation.

## Architecture and workflow
reading -> detector (EWMA, slope, time-window persistence: EARLY then CONFIRMED) -> event store
(tiered retention) -> builder (alert, L1/L2/L3 piecewise-linear layers, background) -> scheduler
(alert, L1, fine, background; fairness holds one tail slot) -> framer (CRC16, max 50 B) ->
channel (hidden capacity, loss, cut-off) -> gateway (dedupe, dependency check, ACK bitmap) ->
progressive reconstruction (ALERT_ONLY, COARSE, PARTIAL_FINE, COMPLETE) -> sensor resume.

- **Adaptive selection / RDO:** only L2/L3 are reordered, greedily by plain-MSE reduction per encoded
  byte against ACKed plus queued-ahead points; a child never precedes its parents. A heuristic.
- **ACK/resume:** unconfirmed items are offered again; an ACK is tied to a contact id and CRC tag.
- **Graceful degradation:** drop delivered events, then raw -> L2 -> L1 -> alert only, announced to the gateway.

## Corrected in Phase 6
| # | Problem (reproduced on Phase 5 code) | Fix |
|---|---|---|
| 1 | 8 stored critical events: a new confirmed flood was discarded and never sent | open event is never the victim; delivered events leave first; an unconfirmed watch may use a ninth slot |
| 2 | Event id wraps at 255: gateway merged two floods and reported COMPLETE | a later start time under the same id clears that event's curve and proofs |
| 3 | Sender item states grew with every contact | superseded versions are forgotten |
| 4 | One very long event exceeded the 1440-reading store | alert-only events are thinned again to peak and latest |

Regression tests for all four fail on the Phase 5 code and pass now. On the 3-day runs, 44,153
per-seed values (warned, L1, fine, complete, RMSE) are identical to the Phase 4 results.

## Open finding, not changed by default: STATUS ahead of curves
When no alert is pending, the STATUS heartbeat (14 B) is queued first even if L1 or refinements are
waiting. This happened in about 55% of contacts that carried curves. It conflicts with the stated
priority order, but two existing tests rely on it, so the default is unchanged.
`Config.status_yields=True` moves it behind curves and background. Paired over 200 seeds:

| capacity | complete % change | L1 % change |
|---|---|---|
| 40 B | +13.3 | +14.6 |
| 60 B | +11.4 | +2.0 |
| 100 B | +3.6 | not significant |

Cost at 100 B: final RMSE +0.0046 m. Enabling it by default needs the two tests to be revised on purpose.
The `priority_violations` metric is 0 in all runs but leaves STATUS out; `status_ahead_pct` reports it.

## Method
200 seeds (0-199), 21 configurations, identical readings, windows and loss draws per seed.
Configurations vary capacity, window duration, gap, outages, losses, event duration, height,
frequency and refinement count (`experiment_config.json`). Mean, median, SD, p5/p25/p75/p95 and 95%
bootstrap CI: `summary.csv`. Paired differences use a sign-flip randomisation test with Holm
correction over the whole family: `paired_*.csv`.

**Baselines.** B1 = fixed order. The brief's B2 (adaptive) and B3 (adaptive + RDO) are one code path
in this project, because RDO is the only adaptive mechanism, so they are reported once. FIFO is an
external reference; its alerts come from a server-side detector and it has no layers.

## Metric definitions (none are combined)
- **Communication:** `total_bytes` uplink airtime + ACK; `overhead_bytes` 8 B per sent frame;
  `payload_bytes` sent minus overhead; `efficiency_pct` new received / total; `windows`; `retx_bytes`;
  `ack_success_pct` ACKs reaching the sensor / ACKs issued.
- **Delivery:** `warned_pct`, `crit_delivery_pct` (true events at or above 4.0 m); delays from true 3.0 m
  crossing, delivered only; `l1_pct`, `fine_pct`, `complete_pct`, `incomplete_pct`; `t_coarse_min`,
  `t_complete_min`; `resumed_*` events with an unconfirmed curve frame that later reached L1 / complete.
- **Reconstruction:** `rmse_final_m` against noise-free truth; `mse_vs_readings_cm2` against sensor readings.
  Error by stage: `error_by_stage.csv`.
- **Scheduling:** `priority_violations`; `status_ahead_pct`; `fine_starved_pct` incomplete events with L1
  but no refinement; `bg_delivered_pct` contacts delivering background; `bg_age_min`;
  `fine_gain_cm2_per_byte` MSE drop per refinement byte in contacts with no new L1 point for that event.
- **Safety:** `false_complete`, `duplicates` (suppressed repeats, a count).

## Results: adaptive RDO against fixed order
| Outcome | Result over 21 configurations |
|---|---|
| Events completed | higher in 17 significantly, lower in none (+0.3 to +14.1 points) |
| Events left with L1 only | fewer (significant in 13) |
| MSE against readings | lower in 20 significantly, by under 1 cm2 |
| Final RMSE against truth | practically unchanged (-0.0012 to +0.0016 m) |
| Critical latency, L1 delivery, bytes | no difference |
| Fine points held | about the same (one configuration slightly lower) |
| Error reduction per refinement byte | **not better overall**: higher in 1, lower in 3 |

So the supported claim is: RDO finishes more events and leaves fewer without any refinement, at equal
bytes and alert latency. It is not supported that RDO gives clearly better fidelity or more value per byte.

Against FIFO at 100 B: events warned 82.1% vs 16.6%, critical delivered 88.9% vs 18.9%, RMSE 0.151 vs
0.550 m. FIFO has higher byte efficiency (70.8% vs 67.5%).

## Invariants checked
| Invariant | Evidence |
|---|---|
| Sender never knows capacity | only the channel reads `Window.capacity_bytes`; signature test |
| Alert first; class order held | 0 violations in 13,600 runs (STATUS caveat above) |
| L1 readable alone; refinements need parents; missing is not received | prefix matrix and all-cut tests |
| Duplicates do not create events; resume keeps state | scenarios 3 and 7, tests |
| Byte accounting consistent | long-run scenario, existing accounting tests |
| RDO uses ACKed and queued-ahead state | existing Phase 3 tests |
| Complete reconstruction within error bound | 1,000 events: max error 3.5 cm (bound 3 cm + 0.5 cm rounding) |
| No false COMPLETE | 0 in all runs |

Refinement starvation is **not** ruled out: there is no guarantee for fine frames, only greedy order.

## Scenarios
Expected and observed: `results/phase6/scenarios.csv` (8 of 8 pass). The pass bar for scenario 2 is only
that the alert arrives and order holds: at 40 B the event stayed ALERT_ONLY.

## Limitations
- A curve frame can be 44-50 B. In a window smaller than the frame at the head of the queue, nothing behind
  it moves. In scenario 2 a 14 B STATUS plus a 44 B L1 frame never fit in 40 B.
- No delivery or completion guarantee. Critical delivery was 88.9% at base.
- Latency means cover delivered events only; compare them with the delivery share.
- A gateway restarted without its snapshot can wrongly report COMPLETE.
- After an id wrap, curve frames that arrive before the new alert are held with the old event until the alert lands.
- Detector diagnostic logs and gateway history grow with run length.
- Bytes are modelled, not airtime; ACKs use no window capacity. One sensor, one gateway.
- RDO's extra completions have not been explained by an ablation.

## Status
- **Implemented and simulation-validated:** the pipeline above, the four fixes, the scenarios and sweeps.
- **Unit-tested only:** retention ladder, gateway restart, late or reordered frames.
- **Theoretical:** behaviour on real radio links.
- **Future work:** LoRa airtime model, capacity-independent smaller L1 frames, persistent storage, real data, several sensors.
