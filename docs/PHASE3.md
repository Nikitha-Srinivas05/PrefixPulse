# Phase 3 (final): adaptive ordering, ACK/resume and closure corrections

All results are simulated, with untuned placeholder parameters, one sensor and one server.

## Commands
    python -m pytest -q                      # 100 passed
    python -m simulator.run_experiments      # 200 seeds, 5 capacities -> results/phase3_final/
    python -m simulator.rdo_check            # isolated ordering test -> results/phase3_final/

`results/summary.csv`, `results/rdo_check.csv` and the older plots are the pre-correction
baseline and were not overwritten.

## Scheduler
Order: alerts (or STATUS), L1, L2/L3, background. Only L2/L3 are ranked:

    D = sum(w_t * (x_t - xhat_t)^2) / sum(w_t)       score = (D_before - D_after) / encoded frame bytes

- `x_t`: raw sensor readings. `xhat`: linear interpolation through the points the server should
  hold, using the centimetre values decoded from the wire.
- Gains are recomputed after every pick. L3 is eligible only after every pending L2 frame of
  its event. If no eligible frame has positive gain, the next in fixed order is taken.
- `w_t = 1` by default (plain MSE). Weight 2 near `l_warn`/`l_crit` is an optional comparison.
- D is normalised per event, so each event counts equally whatever its length. Kept as is.
- Bad candidate metadata (timestamps, event, layer, payload, missing parent) raises `RdoError`;
  that contact keeps fixed order and `rdo_fallbacks` counts it.
- Greedy is a heuristic. RDO is established work and no novelty is claimed for it.

## Fairness
After `routine_every_n_contacts` contacts with no ACKed background, one background frame's
room is held free of fine frames only. It never displaces or precedes alert or L1, stays
behind all queued fine frames, and is an opportunity, not a delivery. An untransmitted
background is rebuilt and offered again; it summarises the last hour, so older quiet data
drops out of the summary.

## Parent completeness
- A curve frame's 4 flag bits: for L1, the number of L1 frames of the event queued this
  contact; for L2/L3, the number of coarser frames of the event queued this contact.
- The server uses and ACKs a child only if it accepted that many coarser frames in the same
  contact. Otherwise it drops the child, and the sensor offers it again with the parent.
  There is no server-side holding buffer.
- This is conservative: if the server already had a parent whose ACK was lost and its resend
  is lost, the child is still refused.
- At most 15 chunks per event and layer are queued per contact. Extra chunks stay pending, and
  children are not queued while a coarser layer overflows.
- `reconstruct` returns a bound only for a layer proven complete and no older than the newest
  held point; otherwise `None`. L3 is never proven. The bound is nominal: points kept from
  earlier builds of a growing event can make the curve differ from the current fit.

## ALERT updates
An alert is offered again when confirmed/closed state, peak step or severity changes, or the
latest level moves at least 0.10 m, or slope at least 0.05 m/min, from what was last ACKed.
CONFIRMED to ACTIVE alone is not an update.

## ACK, retries, identifiers
- ACK: `[device][contact][tag:2][bitmap]`, at most 16 B, so at most 96 frames per contact. The
  tag is the XOR of the acknowledged frames' CRCs.
- A stale ACK under a reused contact id (every 256) is rejected unless the tag also matches
  (byte-identical frames, or roughly a 1 in 65536 chance).
- `SENT_UNACKED` means queued and unconfirmed, not transmitted.
- A retry is counted only for an alert with proof it went out: a later sequence number was
  ACKed and it was not. Cut-off frames and wholly lost ACKs use no retry. So the cap demotes
  less often than before, and never for an alert with nothing ACKed behind it.

## Byte accounting
sent = whole frames on air; received = reached the server; refused = received but parent
missing; new = content not received before; ACKed = confirmed to the sensor; retx = sent
content already sent; cut-off = partial airtime. ALERT identity now includes severity,
latest level and slope. Total = sent + cut-off + ACK bytes.

## Six strategies (200 seeds)
Medians cover only events reached, so read them with the reached share. Baselines send no
alerts: the server runs the detector on their readings, which favours sensor-side detection.
`ours_adaptive_w2` is a variant, not a seventh strategy.

| B | Strategy | Watch min / reached % | Confirmed min / reached % | RMSE first curve / final / near thresholds (m) | Peak error (m) | Bytes per run |
|---|---|---|---|---|---|---|
| 40 | fifo | 1461.0 / 9.0 | 1462.0 / 8.4 | 0.619 / 0.568 / 0.483 | 0.639 | 1090 |
| 40 | latest | 27.5 / 15.0 | - / 0.0 | 0.54 / 0.511 / 0.415 | 0.693 | 515 |
| 40 | priority | 129.7 / 27.8 | 123.1 / 28.6 | 0.965 / 0.685 / 0.442 | 0.018 | 1090 |
| 40 | send_on_delta | 469.7 / 50.0 | 559.8 / 27.9 | 0.602 / 0.041 / 0.031 | 0.06 | 950 |
| 40 | ours_fixed | 131.2 / 79.6 | 131.5 / 65.1 | 0.188 / 0.111 / 0.03 | 0.019 | 1088 |
| 40 | ours_adaptive | 131.2 / 79.6 | 131.5 / 65.1 | 0.19 / 0.112 / 0.03 | 0.019 | 1088 |
| 40 | ours_adaptive_w2 | 131.2 / 79.6 | 131.5 / 65.1 | 0.191 / 0.113 / 0.03 | 0.019 | 1088 |
| 60 | fifo | 1458.2 / 11.9 | 1461.3 / 10.9 | 0.629 / 0.582 / 0.492 | 0.61 | 1612 |
| 60 | latest | 27.5 / 15.8 | - / 0.0 | 0.541 / 0.5 / 0.407 | 0.693 | 521 |
| 60 | priority | 149.4 / 36.5 | 131.3 / 35.6 | 0.905 / 0.532 / 0.322 | 0.018 | 1612 |
| 60 | send_on_delta | 239.8 / 66.5 | 275.8 / 36.8 | 0.591 / 0.033 / 0.027 | 0.052 | 1137 |
| 60 | ours_fixed | 120.5 / 80.9 | 124.3 / 66.1 | 0.179 / 0.107 / 0.023 | 0.019 | 1514 |
| 60 | ours_adaptive | 120.5 / 80.9 | 124.3 / 66.1 | 0.184 / 0.108 / 0.022 | 0.019 | 1513 |
| 60 | ours_adaptive_w2 | 120.5 / 80.9 | 124.3 / 66.1 | 0.184 / 0.108 / 0.022 | 0.019 | 1513 |
| 100 | fifo | 1448.8 / 15.8 | 1451.4 / 14.0 | 0.62 / 0.524 / 0.426 | 0.392 | 2622 |
| 100 | latest | 27.5 / 15.8 | - / 0.0 | 0.541 / 0.5 / 0.407 | 0.693 | 521 |
| 100 | priority | 166.8 / 52.5 | 153.9 / 47.1 | 0.819 / 0.365 / 0.176 | 0.019 | 2622 |
| 100 | send_on_delta | 144.4 / 75.1 | 148.7 / 41.1 | 0.562 / 0.031 / 0.026 | 0.046 | 1209 |
| 100 | ours_fixed | 116.6 / 81.5 | 121.7 / 66.5 | 0.193 / 0.109 / 0.021 | 0.019 | 1964 |
| 100 | ours_adaptive | 116.6 / 81.5 | 121.7 / 66.5 | 0.193 / 0.109 / 0.021 | 0.019 | 1968 |
| 100 | ours_adaptive_w2 | 116.6 / 81.5 | 121.7 / 66.5 | 0.193 / 0.109 / 0.021 | 0.019 | 1966 |
| 150 | fifo | 1435.4 / 20.0 | 1439.6 / 17.2 | 0.607 / 0.459 / 0.344 | 0.297 | 3864 |
| 150 | latest | 27.5 / 15.8 | - / 0.0 | 0.541 / 0.5 / 0.407 | 0.693 | 521 |
| 150 | priority | 154.7 / 63.0 | 154.3 / 55.4 | 0.712 / 0.232 / 0.037 | 0.019 | 3864 |
| 150 | send_on_delta | 116.2 / 77.5 | 115.1 / 42.5 | 0.505 / 0.03 / 0.024 | 0.042 | 1219 |
| 150 | ours_fixed | 116.6 / 81.5 | 121.7 / 66.5 | 0.191 / 0.107 / 0.02 | 0.019 | 2126 |
| 150 | ours_adaptive | 116.6 / 81.5 | 121.7 / 66.5 | 0.191 / 0.107 / 0.02 | 0.019 | 2129 |
| 150 | ours_adaptive_w2 | 116.6 / 81.5 | 121.7 / 66.5 | 0.191 / 0.107 / 0.02 | 0.019 | 2129 |
| 300 | fifo | 1382.3 / 32.4 | 1395.7 / 25.6 | 0.529 / 0.211 / 0.196 | 0.031 | 7542 |
| 300 | latest | 27.5 / 15.8 | - / 0.0 | 0.541 / 0.5 / 0.407 | 0.693 | 521 |
| 300 | priority | 116.6 / 73.5 | 119.7 / 60.8 | 0.551 / 0.147 / 0.019 | 0.019 | 7544 |
| 300 | send_on_delta | 113.9 / 80.2 | 110.7 / 44.1 | 0.319 / 0.03 / 0.024 | 0.04 | 1239 |
| 300 | ours_fixed | 116.6 / 81.5 | 121.7 / 66.5 | 0.187 / 0.096 / 0.02 | 0.019 | 2258 |
| 300 | ours_adaptive | 116.6 / 81.5 | 121.7 / 66.5 | 0.187 / 0.096 / 0.02 | 0.019 | 2258 |
| 300 | ours_adaptive_w2 | 116.6 / 81.5 | 121.7 / 66.5 | 0.187 / 0.096 / 0.02 | 0.019 | 2257 |

## Fixed against adaptive
| B | Scheduler | Fine bytes (new, usable) | Frames received / ACKed | Retx bytes | Refused (parent missing) bytes | Background age (min) |
|---|---|---|---|---|---|---|
| 40 | ours_fixed | 40.6 | 30.2 / 23.8 | 57.0 | 0.0 | 1437.9 |
| 40 | ours_adaptive | 42.4 | 30.5 / 24.0 | 57.6 | 0.0 | 1437.9 |
| 40 | ours_adaptive_w2 | 42.7 | 30.5 / 24.0 | 57.3 | 0.0 | 1437.9 |
| 60 | ours_fixed | 239.0 | 41.5 / 32.7 | 129.4 | 1.4 | 1173.8 |
| 60 | ours_adaptive | 243.5 | 42.1 / 33.3 | 131.8 | 1.6 | 1127.9 |
| 60 | ours_adaptive_w2 | 242.1 | 42.0 / 33.2 | 131.2 | 1.9 | 1129.8 |
| 100 | ours_fixed | 534.5 | 59.6 / 47.1 | 229.8 | 9.4 | 229.3 |
| 100 | ours_adaptive | 536.7 | 59.9 / 47.3 | 230.0 | 11.2 | 231.0 |
| 100 | ours_adaptive_w2 | 536.5 | 59.9 / 47.3 | 229.7 | 11.5 | 230.5 |
| 150 | ours_fixed | 632.8 | 69.3 / 54.5 | 275.3 | 32.3 | 0.9 |
| 150 | ours_adaptive | 633.4 | 69.3 / 54.5 | 274.5 | 33.5 | 0.9 |
| 150 | ours_adaptive_w2 | 633.4 | 69.3 / 54.5 | 273.4 | 32.7 | 0.9 |
| 300 | ours_fixed | 694.8 | 77.4 / 60.6 | 309.8 | 64.9 | 0.7 |
| 300 | ours_adaptive | 695.5 | 77.5 / 60.7 | 309.9 | 66.7 | 0.7 |
| 300 | ours_adaptive_w2 | 695.8 | 77.5 / 60.7 | 309.5 | 66.9 | 0.7 |

**Adaptive ordering does not improve end-to-end results.** Alert metrics are identical. RMSE of
the first curve is slightly worse for adaptive than fixed at 40 B and 60 B and equal from
100 B up.

In isolation (alert and L1 already held, first k fine frames, no channel) plain RDO is
slightly better than fixed:

| Noise (m) | Fine bytes | Fixed | RDO plain | Weight 2 | Weight 4 |
|---|---|---|---|---|---|
| 0.02 | 50 | 0.0725 | 0.0714 | 0.0712 | 0.0712 |
| 0.02 | 100 | 0.0672 | 0.0637 | 0.0638 | 0.0639 |
| 0.02 | 150 | 0.064 | 0.0628 | 0.0629 | 0.063 |
| 0.02 | 250 | 0.0627 | 0.0621 | 0.0621 | 0.0622 |
| 0.02 | 400 | 0.0624 | 0.0618 | 0.0617 | 0.0618 |
| 0.1 | 50 | 0.1246 | 0.1214 | 0.1216 | 0.1224 |
| 0.1 | 100 | 0.123 | 0.1193 | 0.1196 | 0.1206 |
| 0.1 | 150 | 0.1216 | 0.1183 | 0.1185 | 0.1192 |
| 0.1 | 250 | 0.1186 | 0.1168 | 0.1169 | 0.1172 |
| 0.1 | 400 | 0.1168 | 0.1157 | 0.1156 | 0.1157 |

The likely reasons for the difference (not separately tested): end to end, windows are
hours apart, fine frames are lost or cut off, a child needs all its parents in the same
contact, and RDO scores against the sensor's noisy readings while the test scores against the
noise-free truth. Threshold weighting shows no consistent gain, so the default stays 1.0.

## Before and after the corrections
| B | Strategy | Watch / confirmed reached % (before → after) | RMSE first (before → after) | RMSE final (before → after) | Retx bytes | Total bytes |
|---|---|---|---|---|---|---|
| 40 | ours_fixed | 79.6/65.1 → 79.6/65.1 | 0.191 → 0.188 | 0.111 → 0.111 | 57.9 → 57.0 | 1042 → 1088 |
| 40 | ours_adaptive | 79.6/65.1 → 79.6/65.1 | 0.191 → 0.19 | 0.113 → 0.112 | 58.6 → 57.6 | 1042 → 1088 |
| 60 | ours_fixed | 80.9/66.1 → 80.9/66.1 | 0.184 → 0.179 | 0.107 → 0.107 | 129.1 → 129.4 | 1465 → 1514 |
| 60 | ours_adaptive | 80.9/66.1 → 80.9/66.1 | 0.186 → 0.184 | 0.108 → 0.108 | 131.0 → 131.8 | 1465 → 1513 |
| 100 | ours_fixed | 81.5/66.5 → 81.5/66.5 | 0.195 → 0.193 | 0.109 → 0.109 | 223.7 → 229.8 | 1906 → 1964 |
| 100 | ours_adaptive | 81.5/66.5 → 81.5/66.5 | 0.195 → 0.193 | 0.109 → 0.109 | 222.8 → 230.0 | 1909 → 1968 |
| 150 | ours_fixed | 81.5/66.5 → 81.5/66.5 | 0.193 → 0.191 | 0.107 → 0.107 | 248.0 → 275.3 | 2048 → 2126 |
| 150 | ours_adaptive | 81.5/66.5 → 81.5/66.5 | 0.193 → 0.191 | 0.107 → 0.107 | 249.1 → 274.5 | 2051 → 2129 |
| 300 | ours_fixed | 81.5/66.5 → 81.5/66.5 | 0.191 → 0.187 | 0.097 → 0.096 | 252.1 → 309.8 | 2147 → 2258 |
| 300 | ours_adaptive | 81.5/66.5 → 81.5/66.5 | 0.19 → 0.187 | 0.097 → 0.096 | 252.3 → 309.9 | 2147 → 2258 |

- Alert reach and timing did not change.
- ACK bytes rose for every strategy because of the 2-byte tag. Other baseline-strategy
  metrics are unchanged.
- Retransmitted bytes rose at high capacity, and total bytes rose. Alert updates and refused
  children contribute; their separate effects were not measured.

## Known limits
- Children need parents in the same contact or already ACKed, which costs some airtime under loss.
- Event ids wrap at 255; the server does not separate an old and new event with the same id.
- The server assumes receive time equals send time when converting ages.
- Background is starved at low capacity (median age about 24 h at 40 B).
- Link model counts bytes, not LoRa airtime; ACKs use no window capacity.
- Threshold-region RMSE uses samples within 0.5 m of `l_warn` or `l_crit` of the truth.
- No crossing-time error metric.

## Not done (Phase 4 onwards)
Retention ladder (events are capped at `e_max`), persistence across a real reboot (only a
simulated loss of ACK state), ablations and sweeps, animated visualisation or dashboard.
