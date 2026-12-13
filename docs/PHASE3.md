# Phase 3: adaptive ordering, acknowledgement and resume

All numbers are from simulation with untuned placeholder parameters.

## Commands
    python -m pytest -q
    python -m simulator.run_experiments      # 200 seeds; summary.csv and plots (about 4 min here)
    python -m simulator.rdo_check            # ordering test, 200 seeds; rdo_check.csv

## Adaptive ordering (L2/L3 only)
For one event, over the sensor's stored readings x_t:

    D = sum(w_t * (x_t - xhat_t)^2) / sum(w_t)        score = (D_before - D_after) / frame bytes

`xhat` is linear interpolation through the points the server should hold: ACKed points, L1
queued ahead, and fine frames already picked. Gains are recomputed after every pick.

- `w_t = 1` by default (plain mean squared error). `rdo_threshold_weight` raises samples within
  0.5 m of `l_warn` or `l_crit`. There is no separate peak term (L1 always holds the peak) and
  no rate-of-rise term (squared error already penalises a missed sharp change).
- Each event's D is normalised, so events count equally whatever their length.
- Parents: an L3 frame needs the pending L2 frames of its event that overlap it in time. L1 is
  a higher class, so it is always ahead. An L3 frame with no overlapping L2 needs only L1.
- If no eligible frame has a positive gain, the next one in fixed order is taken. This also
  unlocks children behind a parent with no gain of its own (there is no lookahead).
- If D cannot be computed, the fine class stays in fixed order and `rdo_fallbacks` counts it.
- Rate-distortion optimisation is established work, not our invention. Greedy is not optimal.
  No literature comparison has been done, so make no novelty claim for this scheduler.

### Worked example
Server holds a flat line. A, B and C are fine frames of equal size.

| Pick | Frame | Gain per byte |
|---|---|---|
| 1 | B (large bump at 300 s) | 1.52e-02 |
| 2 | A (small bump at 700 s) | 9.47e-04 |
| 3 | C (copy of B) | 0.00e+00 |

B is picked first. C carries the same points as B, so after B its gain is zero.

## ACK, versions and resume
- ACK: `[device][contact][bitmap of sequence numbers]`, capped at 16 B (112 frames).
- Item = (event_id, layer byte, version), kept on the sensor. Each sequence number maps to the
  exact version sent in that contact; ACKs from another contact are ignored.
- The version is not on the wire. The server dedupes on content with ages converted to sensor
  times, before any processing. This assumes it knows the send time, as it does here. A real
  link would need a send timestamp or a version field.
- `SENT_UNACKED` means queued and unconfirmed: the sensor cannot know what was transmitted.
- After 1 send and 3 retries an alert goes behind other alerts, still ahead of all curves. With
  one open alert this changes nothing. It is never deleted by the cap.
- Reboot (simulated): all items return to UNSENT; evidence is kept.

## Time to alert (200 seeds)
Medians cover only events reached, so read them with the reached share. Ours reports the
sensor's watch/confirmed state. Baselines send no alerts, so the server runs the same detector
on their readings; that is a different mechanism and favours sensor-side detection.

| Capacity (B) | Strategy | Watch min / reached % | Confirmed min / reached % | RMSE at first curve (m) | Bytes per run |
|---|---|---|---|---|---|
| 40 | fifo | 1461.0 / 9.0 | 1462.0 / 8.4 | 0.619 | 1054 |
| 40 | latest | 27.5 / 15.0 | none reached | 0.54 | 469 |
| 40 | priority | 129.7 / 27.8 | 123.1 / 28.6 | 0.965 | 1054 |
| 40 | send_on_delta | 469.7 / 50.0 | 559.8 / 27.9 | 0.602 | 916 |
| 40 | ours_fixed | 131.2 / 79.6 | 131.5 / 65.1 | 0.191 | 1042 |
| 40 | ours_adaptive | 131.2 / 79.6 | 131.5 / 65.1 | 0.191 | 1042 |
| 100 | fifo | 1448.8 / 15.8 | 1451.4 / 14.0 | 0.62 | 2573 |
| 100 | latest | 27.5 / 15.8 | none reached | 0.541 | 473 |
| 100 | priority | 166.8 / 52.5 | 153.9 / 47.1 | 0.819 | 2573 |
| 100 | send_on_delta | 144.4 / 75.1 | 148.7 / 41.1 | 0.562 | 1170 |
| 100 | ours_fixed | 116.6 / 81.5 | 121.7 / 66.5 | 0.195 | 1906 |
| 100 | ours_adaptive | 116.6 / 81.5 | 121.7 / 66.5 | 0.195 | 1909 |
| 300 | fifo | 1382.3 / 32.4 | 1395.7 / 25.6 | 0.529 | 7492 |
| 300 | latest | 27.5 / 15.8 | none reached | 0.541 | 473 |
| 300 | priority | 116.6 / 73.5 | 119.7 / 60.8 | 0.551 | 7494 |
| 300 | send_on_delta | 113.9 / 80.2 | 110.7 / 44.1 | 0.319 | 1204 |
| 300 | ours_fixed | 116.6 / 81.5 | 121.7 / 66.5 | 0.191 | 2147 |
| 300 | ours_adaptive | 116.6 / 81.5 | 121.7 / 66.5 | 0.19 | 2147 |

Full table: `results/summary.csv`. Plot: `results/time_to_alert.png`.

## Does adaptive ordering help?
End to end: **no measurable gain**. Alert times are identical and reconstruction error differs
by at most 0.002 m, in both directions. In isolation (alert and L1 held, first k fine frames,
error against the noise-free truth, mean over 800 events):

| Sensor noise (m) | Fine bytes delivered | Fixed | RDO plain | RDO weight 2 | RDO weight 4 |
|---|---|---|---|---|---|
| 0.02 | 50 | 0.0725 | 0.0716 | 0.0714 | 0.0714 |
| 0.02 | 100 | 0.0672 | 0.0632 | 0.0633 | 0.0635 |
| 0.02 | 150 | 0.064 | 0.0622 | 0.0622 | 0.0625 |
| 0.02 | 250 | 0.0627 | 0.0618 | 0.0618 | 0.0619 |
| 0.1 | 50 | 0.1246 | 0.1213 | 0.1215 | 0.1224 |
| 0.1 | 100 | 0.123 | 0.1193 | 0.1196 | 0.1207 |
| 0.1 | 150 | 0.1216 | 0.1183 | 0.1185 | 0.1191 |
| 0.1 | 250 | 0.1186 | 0.1168 | 0.1169 | 0.1173 |

Plain RDO beats fixed order slightly. Threshold weighting shows no consistent gain, so the
default stays at 1.0.

## Known limits
- False watches: about 0.8 per 3-day run for ours (sensor spikes); false confirmations 0.
- Background is starved at low capacity: median age of the last ACKed one is about 24 h at 40 B
  and under 1 min at 150 B. A fairness slot is an opportunity, not a delivery.
- STATUS frames take about 250 B per run; whether to send them this often is untuned.
- `reconstruct` reports the bound of the finest layer received, even if only part arrived.
- The link model counts bytes, not airtime, and ACKs cost no window capacity.
- `results/summary.csv` from Phase 2 did not match the Phase 2 code; it has been regenerated.
  Do not quote the old numbers. `BUILD_GUIDE.pdf` has not been regenerated.

## Not done (Phase 4)
Retention ladder (events are still capped at `e_max` with no notice), ablations, parameter
sweeps, CUSUM comparison, spread across seeds for all metrics, dashboard, multiple sensors.
