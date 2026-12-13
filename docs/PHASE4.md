# Phase 4: retention, safe degradation, recovery, evaluation

All results are simulated: one sensor, one gateway, synthetic water levels, untuned parameters.

## Commands
    python -m pytest -q
    python -m simulator.prefix_test
    python -m simulator.sweeps          # about 15 min; delete results/phase4/sweep_raw.csv for a fresh run
    python -m simulator.sweeps --report
    python -m simulator.challenger

## Gateway stages (`Server.view(event_id)`)
| Stage | Meaning |
|---|---|
| NOTHING | no alert yet (points may be held) |
| ALERT_ONLY | alert; L1 not proven complete (partial L1 points are flagged `coarse_partial`) |
| COARSE | alert and complete L1 |
| PARTIAL_FINE | plus some L2/L3 |
| COMPLETE | everything the sensor had pending, **as of** `complete_as_of` |

The curve holds received points only. Linear interpolation between them is an estimate, not a measurement.

## Degradation, dependencies, recovery
- A child frame is used only if its coarser layers arrived or were already ACKed; otherwise it is dropped and sent again.
- A previously unused bit marks the last pending curve frame, or an alert when no curve point is pending. Frame sizes are unchanged. `Packet.final` is new in `common.py`.
- Newer event news revokes COMPLETE. An older alert never replaces a newer one. Late frames do not disturb the current contact.
- `snapshot()` / `restore()` carry gateway state over a restart (pickle: load only your own files).
- Sensor ladder, above 90% of event-store capacity: drop fully ACKed closed events, then raw → L2 → L1 → alert only, lowest severity then oldest. A DEGRADATION frame tells the gateway, and that event is never called complete. The 8-event cap drop is now logged.

## Metric definitions
Delivery, representation, fidelity and safety are kept separate. "Events" are sensor watches and events.
- **Delivery:** `warned_pct`, `alert_delay_min` (true events that cross the warning level; delay over warned ones only); `alert_delivery_pct` (sensor events whose alert arrived); `bytes` (uplink plus ACK); `efficiency_pct` (new received bytes / total).
- **Representation:** `l1_pct` (events with complete L1, i.e. a valid coarse curve); `fine_pct` (final L2+L3 points held); `complete_pct` (COMPLETE at run end); `incomplete_pct` (complete L1 but not COMPLETE); `t_coarse_min`, `t_complete_min` (from event start, only events that got there).
- **Fidelity:** `rmse_final_m` (held points against noise-free truth); error by stage (against sensor readings).
- **Safety and recovery:** `false_complete` (COMPLETE claimed with a sensor point missing); `identity_pct` (events whose alerts all gave one start time); `resumed_coarse_pct`, `resumed_complete_pct` (events with an unconfirmed curve frame at some contact that later reached L1 / complete); `duplicates` (repeated items the gateway suppressed, a count and not a rate).
- **Starvation:** `bg_age_min`, and the share of events never completed.

## Prefix-failure matrix
Fixed storm, channel loss off, so only the cut-off acts.

| Scheduler | Cut | Frames | Identifiable | Stage | Coarse valid | Refinement points | Missing | RMSE m | Kept after resume | Resumes (contacts) |
|---|---|---|---|---|---|---|---|---|---|---|
| ours_fixed | before alert | 0/7 | False | NOTHING | False | 0 | alert+coarse+refinements_pending | - | True | True (1) |
| ours_fixed | immediately after alert | 1/7 | True | ALERT_ONLY | False | 0 | coarse+refinements_pending | - | True | True (1) |
| ours_fixed | during L1 | 1/7 | True | ALERT_ONLY | False | 0 | coarse+refinements_pending | - | True | True (1) |
| ours_fixed | immediately after L1 | 2/7 | True | COARSE | True | 0 | refinements_pending | 0.0714 | True | True (1) |
| ours_fixed | during L2 | 3/7 | True | PARTIAL_FINE | True | 8 | refinements_pending | 0.0398 | True | True (1) |
| ours_fixed | between L2 and L3 | 4/7 | True | PARTIAL_FINE | True | 9 | refinements_pending | 0.0332 | True | True (1) |
| ours_fixed | during L3 | 5/7 | True | PARTIAL_FINE | True | 17 | refinements_pending | 0.016 | True | True (1) |
| ours_fixed | after complete transmission | 7/7 | True | COMPLETE | True | 18 | none | 0.0056 | True | True (0) |
| ours_adaptive | before alert | 0/7 | False | NOTHING | False | 0 | alert+coarse+refinements_pending | - | True | True (1) |
| ours_adaptive | immediately after alert | 1/7 | True | ALERT_ONLY | False | 0 | coarse+refinements_pending | - | True | True (1) |
| ours_adaptive | during L1 | 1/7 | True | ALERT_ONLY | False | 0 | coarse+refinements_pending | - | True | True (1) |
| ours_adaptive | immediately after L1 | 2/7 | True | COARSE | True | 0 | refinements_pending | 0.0714 | True | True (1) |
| ours_adaptive | during L2 | 3/7 | True | PARTIAL_FINE | True | 1 | refinements_pending | 0.059 | True | True (1) |
| ours_adaptive | between L2 and L3 | 4/7 | True | PARTIAL_FINE | True | 9 | refinements_pending | 0.0332 | True | True (1) |
| ours_adaptive | during L3 | 5/7 | True | PARTIAL_FINE | True | 17 | refinements_pending | 0.016 | True | True (1) |
| ours_adaptive | after complete transmission | 7/7 | True | COMPLETE | True | 18 | none | 0.0056 | True | True (0) |

### Every whole-frame cut on generated events (200 seeds)
| scheduler | states | cuts | false_complete | coarse_missing | held_point_changed | resume_failed | alert_first_% | events_complete_worse_than_coarse | events_paired |
|---|---|---|---|---|---|---|---|---|---|
| ours_fixed | 800 | 10670 | 0 | 0 | 0 | 0 | 100.0 | 14 | 731 |
| ours_adaptive | 800 | 10861 | 0 | 0 | 0 | 0 | 100.0 | 3 | 734 |

`events_complete_worse_than_coarse`: a few events had higher error with all refinements than with L1 alone (cause not tested). Refinements never change held points, but do not always lower error.

### Error by stage (against sensor readings; PARTIAL_FINE = half the refinement frames)
| scheduler | stage | events | mean_rmse_m | median_rmse_m |
|---|---|---|---|---|
| ours_fixed | COARSE | 731 | 0.0385 | 0.0328 |
| ours_fixed | PARTIAL_FINE | 731 | 0.0192 | 0.0189 |
| ours_fixed | COMPLETE | 731 | 0.0138 | 0.0113 |
| ours_adaptive | COARSE | 734 | 0.0384 | 0.0328 |
| ours_adaptive | PARTIAL_FINE | 734 | 0.018 | 0.0178 |
| ours_adaptive | COMPLETE | 734 | 0.0126 | 0.011 |

## Sweeps (200 seeds, one factor at a time, base 100 B)
`ours_adaptive` **is** the plain-MSE RDO scheduler, so the fixed/adaptive/RDO comparison is FIFO, fixed, RDO. Median, SD and CI for every metric: `results/phase4/sweep_summary.csv`. Configurations: `configs.json`.

| Config | Warned % (FIFO / ours) | Alert delay min (FIFO / fixed) | L1 % | Complete % fixed | Complete % RDO | RDO−fixed complete, points [95% CI] | RMSE m (FIFO / fixed / RDO) |
|---|---|---|---|---|---|---|---|
| base | 16.6 / 82.1 | 1392 / 243 | 95.0 | 67.6 | 71.6 | +4.0 [2.4, 5.8] | 0.550 / 0.151 / 0.151 |
| capacity_40 | 9.5 / 80.0 | 1463 / 251 | 63.7 | 7.5 | 12.5 | +5.0 [3.5, 6.5] | 0.615 / 0.170 / 0.171 |
| capacity_60 | 12.5 / 81.2 | 1460 / 244 | 87.9 | 23.2 | 37.3 | +14.1 [11.4, 16.8] | 0.607 / 0.143 / 0.145 |
| capacity_150 | 21.1 / 82.1 | 1291 / 240 | 97.6 | 81.6 | 84.1 | +2.5 [1.3, 3.8] | 0.457 / 0.139 / 0.139 |
| capacity_300 | 31.6 / 82.1 | 1050 / 240 | 99.2 | 91.6 | 92.9 | +1.3 [0.3, 2.5] | 0.301 / 0.127 / 0.127 |
| duration_fixed_6s | 17.0 / 82.1 | 1398 / 240 | 95.5 | 63.2 | 67.0 | +3.8 [1.7, 5.9] | 0.559 / 0.141 / 0.142 |
| duration_wide_1_11s | 16.4 / 81.8 | 1387 / 243 | 94.8 | 67.5 | 71.5 | +4.0 [2.2, 5.9] | 0.536 / 0.148 / 0.148 |
| gap_30min | 20.6 / 74.0 | 1001 / 511 | 95.3 | 76.6 | 79.9 | +3.3 [2.1, 4.6] | 0.319 / 0.130 / 0.129 |
| gap_4h | 12.4 / 84.4 | 1451 / 256 | 94.4 | 41.0 | 54.6 | +13.6 [11.1, 16.2] | 0.614 / 0.145 / 0.145 |
| event_duration_x0.5 | 11.9 / 76.1 | 1364 / 261 | 95.1 | 77.9 | 80.0 | +2.1 [1.0, 3.3] | 0.522 / 0.124 / 0.124 |
| event_duration_x2 | 23.6 / 86.9 | 1440 / 248 | 94.9 | 45.2 | 55.4 | +10.2 [7.6, 12.7] | 0.529 / 0.164 / 0.163 |
| event_height_x0.8 | 13.5 / 77.3 | 1401 / 261 | 95.7 | 70.6 | 74.1 | +3.6 [2.0, 5.3] | 0.439 / 0.155 / 0.155 |
| event_height_x1.3 | 18.9 / 87.0 | 1396 / 252 | 95.1 | 65.2 | 70.4 | +5.2 [3.2, 7.0] | 0.718 / 0.141 / 0.141 |
| refinements_fewer | 16.6 / 82.1 | 1392 / 243 | 95.0 | 83.8 | 84.0 | +0.3 [-0.7, 1.3] | 0.550 / 0.149 / 0.149 |
| refinements_more | 16.6 / 82.1 | 1392 / 243 | 95.0 | 50.6 | 59.4 | +8.8 [6.8, 11.0] | 0.550 / 0.151 / 0.152 |
| stable_channel | 28.8 / 92.4 | 1377 / 96 | 99.6 | 92.8 | 93.9 | +1.1 [0.3, 1.9] | 0.510 / 0.132 / 0.132 |
| unstable_channel | 9.4 / 76.8 | 1451 / 499 | 83.3 | 19.4 | 27.3 | +7.9 [5.5, 10.2] | 0.575 / 0.157 / 0.159 |
| recovery_1_6h | 24.2 / 92.5 | 1430 / 103 | 99.6 | 83.2 | 86.0 | +2.8 [1.5, 4.1] | 0.587 / 0.139 / 0.139 |
| recovery_1_3d | 5.1 / 73.9 | 1408 / 915 | 75.5 | 21.4 | 30.3 | +8.8 [6.7, 11.1] | 0.649 / 0.156 / 0.157 |

| Base metric (mean over seeds) | ours_fixed | ours_adaptive (RDO) |
|---|---|---|
| alert_delivery_pct | 99.0 | 99.0 |
| l1_pct | 95.0 | 95.0 |
| fine_pct | 73.1 | 73.0 |
| complete_pct | 67.6 | 71.6 |
| incomplete_pct | 27.4 | 23.4 |
| resumed_coarse_pct | 94.7 | 94.7 |
| resumed_complete_pct | 63.9 | 67.5 |
| identity_pct | 100.0 | 100.0 |
| t_coarse_min | 236.8 | 236.8 |
| t_complete_min | 539.7 | 513.5 |
| bytes | 1963.7 | 1967.7 |
| efficiency_pct | 67.5 | 67.5 |
| bg_age_min | 626.2 | 634.5 |
| duplicates | 5.2 | 5.3 |
| false_complete | 0.0 | 0.0 |

### Findings
- RDO completed more events than fixed order, with the paired interval above zero in 18 of 19 configurations. The gain is largest with scarce or infrequent windows.
- It did not improve alert delay, and RMSE differences are very small in both directions. It held slightly fewer fine points in some configurations.
- Why it completes more events has not been tested. Intervals are not corrected for multiple comparisons.
- Times to completion cover only completed events, so compare them with the completion share.
- The five-capacity Phase 3 table (`results/phase4/main/summary.csv`) is identical to `results/phase3_final/summary.csv`.

## Challenger: crossing-time ranking (not adopted)
Negative means a smaller crossing-time error than plain MSE.

| test | budget_B | unit | n | crossing_minus_mse | ci95_lo | ci95_hi |
|---|---|---|---|---|---|---|
| isolated_fine_bytes | 50 | s | 200 | -13.47778 | -16.56881 | -10.56437 |
| isolated_fine_bytes | 100 | s | 200 | -1.07586 | -2.30562 | 0.03892 |
| isolated_fine_bytes | 150 | s | 200 | -1.31371 | -2.27305 | -0.39406 |
| end_to_end_capacity | 60 | s | 200 | -0.46034 | -1.29664 | 0.35626 |
| end_to_end_capacity | 100 | s | 200 | -0.01145 | -0.66432 | 0.65216 |
| end_to_end_capacity | 150 | s | 200 | 0.0332 | -0.24535 | 0.29584 |

It helps when refinements are tested in isolation and shows no clear end-to-end gain, so plain MSE stays.

## Status
- **Implemented and simulation-tested:** stages, dependency handling, ACK/resume recovery, metrics, matrix, sweeps.
- **Unit-tested only:** retention ladder (the sweeps do not measure it), gateway restart, late and reordered frames.
- **Guarantees:** none about delivery. COMPLETE assumes the gateway keeps its state and frames are dated by their send time.

## Known limits
- A gateway restarted **without** its snapshot can wrongly claim COMPLETE after a partial resend.
- Frames carry ages, not absolute times. A frame delivered long after it was sent would be misdated by a real receiver.
- Event ids wrap at 255. Sensor reboot is simulated as loss of ACK state only.
- COMPLETE means all of the sensor's compressed representation (fine error bound), not every raw reading.
- The link model counts bytes, not airtime; ACKs use no window capacity.

## Future work
Persistent sensor storage, LoRa airtime model, real sensor data, ablation of why RDO completes more events.
