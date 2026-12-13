# Demo script and Q&A

Open `demo/demo.html` (works offline). Rebuild with `python -m demo.build`.

## About 3 minutes
1. **Problem (20 s).** A sensor gets a few seconds of connectivity and does not know how many. What arrives first must be usable.
2. **Cut the storm (60 s).** Slider at 2: alert and coarse curve. Orange dots show FIFO with the same bytes: old calm readings, no alert. Drag to 1, then to the end.
3. **Failures (40 s).** Lost ACK: resent, deduplicated. Full buffer: degraded, announced, never called complete.
4. **Time to alert (30 s).** At 100 B, median time to early watch: ours 116.6 min with 81.5% of events reached; FIFO 1448.8 min with 15.8%.
5. **Limits (20 s).**

## Wording
| Do not say | Say |
|---|---|
| Any prefix is the best message of that length | Every prefix from the alert onward is useful; the order is a heuristic |
| Every packet stands alone | Packets decode independently; refinements need their parent curve |
| Value-per-byte ordering | Strict priority; value per byte only among refinements |
| 30 sensors, MQTT, Streamlit (Round 1) | We simulated one sensor and one gateway, with an offline HTML demo |

## Q&A
- **Why is the median alert about two hours?** Windows arrive on average every 120 minutes in the simulation. The wait for a window dominates.
- **Does a baseline ever beat you?** Yes. Send-on-delta has lower final RMSE (0.030 against 0.107 m at 150 B) and a slightly shorter median watch time at 150 and 300 B. It reaches fewer events (confirmed 42.5% against 66.5% at 150 B). Latest-only is faster on the few events it reaches.
- **Is adaptive ordering better?** It completes more events. It does not improve alert delay, and error barely changes. We have not tested why.
- **Why not predict the window length?** A wrong guess wastes or truncates the window, and irregular windows are the case we care about.
- **Why time-window persistence?** With 0.15 m noise, median confirmation delay was 50 s against 140 s for consecutive samples (detector only, 200 seeds).
- **Does a 2 s window fit?** The alert frame is 23 B. We model bytes, not airtime; at LoRa SF12 a 50 B payload takes about 2.8 s.
- **What does "complete" mean?** The sensor's whole compressed curve had arrived as of that time, not every raw reading.
- **Can background starve?** Yes, at low capacity. Event data goes first and we report background age.
- **What is new?** To our knowledge, the combination. PLA, ACK-resume and rate-distortion ordering are each established.
- **What is not proven?** Real LoRaWAN, real sensors, many sensors sharing a gateway.
