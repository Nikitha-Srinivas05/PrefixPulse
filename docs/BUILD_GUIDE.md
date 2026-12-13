# PS2 Short Window: Round 2 Build Guide (updated 12 Dec 2026)

Team Null Pointers. Member 1 = Nanditha R (simulator, baselines, metrics, plots). Member 2 = Nikitha Srinivas (sensor logic, packets, decoder). Simulation only. Build window assumed: Sat 12 Dec 2:00 PM to Sun 13 Dec 4:00 PM IST. To continue in a new chat, paste Section 13 and the section you are working on.

## 0. First 15 minutes
- Read the revealed problem statement. If the scenario differs, keep the architecture and apply Section 11.
- Confirm demo slot, format and whether pre-written code is allowed.
- Commit the repo and keep the Section 9 interfaces.

## 1. What we are building
A sensor with a buffer of readings gets a short, unpredictable connection window. It sends independently decodable packets in priority order: critical alert, coarse event curve, fine refinements, routine background. The sensor never knows the window capacity. Packets are acknowledged, unacknowledged evidence is kept, and a full buffer degrades gracefully and records what was dropped.

The claim is the combination (event-anchored items, value-per-byte ordering, ACK-resume, event-safe retention), not any one technique. Say "to our knowledge". The scheduler is a heuristic.

## 2. Architecture (the Round 1 design, unchanged in structure)
[[DIAGRAM]]

| Module | Job | Simpler fallback | Phase 1 state |
|---|---|---|---|
| Tiered buffer + retention | Store readings, protect event evidence | Drop oldest quiet data | Stub |
| Event detector | EARLY watch, time-window confirmation, recovery | Level threshold only | Done |
| Item builder | Alert header, progressive PLA layers, background | min/max/last bins | Stub |
| Prefix scheduler | Strict priority, value per byte within fine, fairness | Fixed template | Order rule done |
| Framer + resume | CRC, sequence, ACK-resume | Resend alert until ACKed | Framing done |
| Decoder + ACK | CRC check, dedupe, ACK bitmap | Same | Stub |
| Reconstructor, alert engine, dashboard | Curve, watch/alert, time-to-alert | Static plots | Stub |

## 3. How the updated decisions fit the original design
| Decision | Original part | Relation | What changes and why |
|---|---|---|---|
| Time-window persistence | Event detector (slope + persistence) | Extends; replaces the consecutive-k mechanism only | Share of readings in a rolling time window. Tolerates a noisy reading. Same family as sliding M-of-N detectors and alarm delay-timers. |
| EWMA smoothing | Event detector (slope) | Complements | Weight now follows the real gap between readings. |
| Slope (rate of rise) | Event detector | Retained | Opens the watch before the warning level. |
| Recovery level | Event detector | Extends | Stops state flapping around the threshold. |
| CUSUM (Page, 1954) | Event detector | Would overlap with persistence | Not adopted in Phase 1: it needs a reference level and drift value we cannot yet justify. Optional Phase 4 comparator. |
| Strict priority | Prefix scheduler | Constrains value per byte | Value per byte ranks only within the fine class. Alert and coarse are never scored against routine data. |
| Periodic fairness | Prefix scheduler | Replaces the 15% byte reserve | A reserve needs a known capacity. Fairness only holds a queue slot at the tail. |
| Event-anchored progressive PLA | Item builder | Retained | Swinging door and progressive PLA (Swing-RR, Sensors 2025) are prior work; cite them. |
| CRC, sequence, ACK-resume | Framer, decoder | Retained | No change. |
| Event-safe tiered retention | Buffer | Retained | No change. |

References for persistence: Abraham, APL-UW TR 2504 (sliding M-of-N detectors); University of Alberta thesis on generalized delay-timers (n1 of n samples).

Wording to correct on slides: say "independently decodable" (a refinement still needs its parent curve) and "a good message of that length" (greedy ordering is not optimal).

## 4. Data model and packet format
Times in packets are seconds before transmit (uint32 age; no clock sync). Levels are uint16 centimetres.

| Field | Bytes |
|---|---|
| type (4 bits) and flags (4 bits) | 1 |
| device id, contact id, sequence, event id, layer | 1 each |
| payload | up to 42 |
| CRC16 | 2 |

Overhead 8 B, frame at most 50 B. ALERT payload 15 B (23 B frame). CURVE payload: 4 B base age plus up to 8 points of 4 B. ACK downlink: device, contact id, then a bitmap of received sequence numbers; the sensor maps each number back to what it sent. An item is (event id, layer, version) with state UNSENT, SENT_UNACKED or ACKED.

## 5. Algorithms
Phase 3 changed the ACK format, retry counting and parent handling. Where this section differs, `docs/PHASE3.md` is correct.

### 5.1 Event detector
- EWMA with a 60 s half-life; slope over the last 120 s, in metres per minute.
- Surge condition: level >= L_warn, or slope >= s_hi with the raw level not fallen back.
- EARLY WATCH on the first reading that meets it; the alert is flagged EARLY.
- CONFIRMED when the surge share in the last 300 s is at least 0.6, the watch spans at least 180 s, and at least 3 surge readings exist (2 when the window only holds 2).
- Recovery below L_warn minus hysteresis. A watch also needs an empty window of hits; an event needs 15 quiet minutes.
- A re-rise within the merge gap keeps the id and must confirm again.
- Watches and confirmations are logged and scored separately.
- Severity: 1.0 at or above L_crit and 0.6 at or above L_warn once confirmed; 0.3 for EARLY or unconfirmed.

### 5.2 Item builder
- ALERT header from event state; with no event, STATUS with the latest level.
- Layers by top-down Douglas-Peucker with vertical error: L1 coarse (always holds the peak), L2 mid, L3 fine. Halve the error bound near L_warn.
- BACKGROUND: coarse fit of recent quiet readings, at most 8 points; newer replaces unsent older.

### 5.3 Scheduler
- Order: alerts (severity, then recency), coarse L1, fine layers, background. No event: STATUS first.
- Within fine: greedy by reduction in event reconstruction error per encoded byte, parent before child (details and results in PHASE3.md). Plain mean squared error by default.
- No byte reserve. The sender queues up to its own queue limit; the channel decides how many fit.
- Fairness: after N contacts without an ACKed background, hold one background slot at the tail of the queue. Background never moves ahead of fine.
- Consequence: fairness gives an opportunity, not a guarantee. A long fine backlog can delay background. Report the age of the last delivered background.
- Fallback: fixed template ALERT, L1, L2, L3, BACKGROUND.

### 5.4 ACK and resume
- Sent items become SENT_UNACKED; an ACK sets ACKED; unacked items return next window.
- Alerts resend until ACKed; after 3 retries they go behind other alerts. Versions stay on the sensor; the server dedupes by content before processing. ACK at most 16 B.
- After a reboot, treat everything as unacknowledged.

### 5.5 Retention ladder (above 90% full)
- Drop ACKed data, then bin quiet readings (min, max, last).
- Degrade unacknowledged events by severity then age: raw, L2, L1, alert only.
- Cap stored events; flag each degradation and queue a DEGRADATION item.

## 6. Simulator and evaluation
- Data: diurnal baseline plus noise; flash, slow, short surge, single-sample spike, overlapping events.
- Windows: exponential gaps (mean 120 min), occasional long outages up to 72 h, duration 2 to 10 s, mean capacity swept 40, 60, 100, 150, 300 B. Packet loss, ACK loss, mid-packet cut-off.
- Strategies: FIFO, latest-only, priority queue, send-on-delta, ours (fixed), ours (adaptive).
- Ablations: no early watch, consecutive vs time-window, shuffled layer order, no fairness, FIFO overwrite instead of ladder, no ACK, optional CUSUM.
- Metrics: time to watch and time to confirmed alert (separately), critical events delivered, missed and false alerts, peak and crossing-time error, bytes including ACKs, background age, evidence survival, prefix pass rate.
- At least 200 seeds; median and interquartile range.
- Prefix test: for every cut after k packets, k >= 1 gives a correct alert, k >= 2 a readable curve, and nothing depends on a missing parent.

## 7. Failure test matrix
| Scenario | Expected |
|---|---|
| Sudden dangerous rise | EARLY at first steep sample, confirmed later |
| Short surge that subsides | Unconfirmed excursion, sent low priority |
| Single-sample spike | Watch only, never confirmed |
| Noisy reading during a rise | Still confirms |
| Data gap during a watch | Gap alone cannot confirm |
| Window cuts mid-packet | Partial dropped, earlier decode, rest re-queued |
| ACK lost | Resent, deduped, bytes counted |
| 40 B budget | Alert still fits |
| Full buffer during event | Quiet data degraded first |
| Constant fine backlog | Background waits; its age is reported |
| Reboot | All resent, no corruption |

## 8. Roadmap
| Phase | Hours | Member 1 | Member 2 | Pass criteria |
|---|---|---|---|---|
| P1 Foundations (done) | H1-5 | Generator, channel, baselines | Packets, detector | CP1: tests pass |
| P2 Thin end-to-end | H5.5-10.5 | Server, reconstructor, alerts, metrics | Builder, fixed scheduler using build_queue, framer | CP2: one storm end to end; watch and confirmed time-to-alert |
| P3 Adaptive + ACK | H11-13.5 | ACK channel, byte counting | Greedy fine ranking, resume, fairness counter | CP3: six strategies, first plot |
| Sleep | H13.5-17.5 | Rest | Rest | |
| P4 Retention + sweeps | H17.5-21.5 | Sweeps, ablations (consecutive, CUSUM) | Ladder, threshold tuning, prefix test | CP4: one command reproduces plots |
| P5 Demo + docs | H21.5-23.5 | Figures, demo view | README, limits, Q&A | CP5: clean checkout demo |
| P6 Rehearse | H23.5-26 | Rehearse | Backup recording | Submit |

Cut order if behind: live dashboard; extra sweeps and CUSUM; adaptive scheduler; full ladder; ACK bitmap. Never cut: simulator and baselines, detector, alert-first packets, prefix test, time-to-alert plot.

## 9. Interfaces and config
- detector.update(reading) -> changed events; detector.watch_log, confirm_log
- build_items(event, readings, cfg) -> items; build_background(readings, cfg) -> item
- build_queue(alerts, coarse, fine, background, due, limit_bytes) -> frames
- plan_contact_*(budget, now, store, cfg) -> packets
- encode(packet) -> bytes; decode(bytes) -> packet
- server.receive(bytes, t) -> ack or None; server.reconstruct(event_id) -> curve, band

| Parameter (placeholder) | Value |
|---|---|
| Sampling | 60 s (sensitivity 10, 30, 300) |
| L_warn, L_crit, hysteresis | 3.0 m, 4.0 m, 0.2 m |
| s_hi | 0.15 m/min |
| Window, share, minimum surge readings | 300 s, 0.6, 3 |
| Quiet, merge gap | 15 min, 20 min |
| Error bounds | 0.30, 0.10, 0.03 m |
| Fairness N, retry cap | 4 contacts, 3 |
| Buffer, stored events | 1440 readings, 8 |

## 10. Demo and Q&A
- Problem in 20 s; replay one storm with the window cut after two packets; show time-to-alert against budget; show a lost ACK or full buffer; state limits.
- Why not predict window length? It breaks when windows are irregular.
- Why not three consecutive samples? One noisy reading resets it. On our synthetic data with 0.15 m noise, median confirmation delay was 50 s with the window rule and 140 s with consecutive (200 seeds, detector only).
- Can background starve? It can wait under a long fine backlog. We chose event data first and report background age.
- Is the scheduler optimal? No, greedy heuristic.
- Does a 2 s window fit? By the LoRa airtime formula at 125 kHz, a 50 B payload at SF12 takes about 2.8 s. State that we assume a faster setting, or keep the first frame small. Our simulator models capacity in bytes, not airtime.
- Not proven by simulation: real LoRaWAN behaviour, real sensors, many sensors sharing a gateway.

## 11. If the problem differs
Another sensor: replace generator, thresholds, units. Another contact model: change the window generator. Another objective: keep prefix and mandatory items, rewrite the value function.

## 12. Working with AI tools
Claude writes and reviews code and tests, ChatGPT is a second opinion, Antigravity the backup. Ask one function at a time, have the other member test it, and make sure both can explain every part.

## 13. Context block for a new chat
Hacker Town Track 1 PS2 The Short Window. Team Null Pointers. Original architecture: tiered buffer, event detector, item builder (progressive PLA), prefix scheduler, framer/resume; gateway decoder, reconstructor, alert engine, dashboard. Decisions: time-window persistence with EARLY WATCH and recovery level; strict order alert, coarse, fine, background; periodic fairness as a tail queue slot, no byte reserve; sender never knows capacity. Phases 1 to 3 done. Next: Phase 4.

| Checkpoint | Done | Notes |
|---|---|---|
| CP1 | Yes | Tests pass |
| CP2 | Yes | End to end, ACK-resume, results/summary.csv |
| CP3 | Yes | Six strategies and plot; adaptive shows no end-to-end gain, see PHASE3.md |
| CP4 | | |
| CP5 | | |
