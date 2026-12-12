# Phase 1: Foundations

## Status
| Part | State |
|---|---|
| Synthetic data (flash, slow, short surge, spike, overlap) | Done |
| Window, loss, ACK-loss and cut-off model (capacity hidden) | Done |
| Four baselines | Done (toy ACK, ACK bytes not yet counted) |
| Packet format with CRC16 and sequence number | Done |
| Event detector, time-window persistence | Done |
| Priority order and fairness queue rule | Done (rule only, no items to schedule yet) |
| Item builder, scheduler planning, resume, retention, server | Stubs (Phases 2 to 4) |

Phase 1 is not yet end to end: nothing of ours is sent over the simulated link.

## Event detector
1. **Condition:** level >= `l_warn`, or slope >= `s_hi` while the raw level has not fallen back.
2. **EARLY WATCH:** opens on the first reading that meets it.
3. **CONFIRMED:** within the last `window_s`, the share of readings meeting the condition is at
   least `confirm_fraction`, the watch spans `confirm_fraction * window_s`, and there are at
   least `min_hits` surge readings. The last two stop bursts and data gaps from confirming.
4. **Recovery:** held until the level is below `l_warn - hysteresis_m` (and, for a watch, no
   surge reading remains in the window; for an event, `quiet_s` has passed).
5. A re-rise within `merge_gap_s` keeps the event id but must confirm again.

EWMA smoothing and slope use timestamps, so uneven and missing readings are handled.
`watch_log` and `confirm_log` are scored separately by `detection_summary`.

Known limits: a level hovering between recovery and warning keeps a watch open (no expiry);
a surge shorter than the confirm span stays a watch; `s_hi` and the fractions are untuned.

## Fairness
Order is always alert, coarse, fine, background. After `routine_every_n_contacts` contacts
without an ACKed background, `build_queue(..., due=True)` holds room for one background frame
at the tail of the sender's own queue. It is delivered only if the window outlasts everything
above it. Under a constant fine backlog it can still wait. That is the cost of strict order.

## Checked results (200 seeds, detector only, synthetic data)
| Noise (m) | Missing readings | Time-window median delay (s) | 3-consecutive median delay (s) |
|---|---|---|---|
| 0.02 | 0% | 130 | 130 |
| 0.15 | 0% | 50 | 140 |
| 0.02 | 20% | 150 | 150 |
| 0.15 | 20% | 120 | 170 |

Delay is from true threshold crossing to confirmation. Both rules left 25% of true events
unconfirmed (presumably the 2 to 3 minute surge, one of four per run). Extra confirmations
were at most 0.01 per run. The window rule's extra-confirmation behaviour has only been
tested on this generator. Reproduce: `python -m simulator.compare_persistence`.
