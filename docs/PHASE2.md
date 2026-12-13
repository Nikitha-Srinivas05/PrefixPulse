# Phase 2: thin end to end

## Added
- `sensor/builder.py`: progressive Douglas-Peucker layers L1 to L3, background summary
- `sensor/node.py`: detector, event evidence, scheduler, framing
- `sensor/resume.py`: ACK bitmap and resume (pulled forward from Phase 3 for a fair comparison)
- `server/server.py`: decode, dedupe, reconstruct, watch/confirmed evidence, ACK
- `simulator/run_experiments.py`: five strategies, five window sizes, table and plots

## Reading the results
- "Warned": the server holds a level at or above `l_warn` from that event. Same rule for all.
- Median delay counts only warned events, so compare it together with the warned share.
  `latest` has the lowest delay because it only catches events in progress.
- Window gaps (mean 2 h, some outages) dominate delay. No scheduler beats the next window.
- `false_per_run` includes unconfirmed watches on sensor spikes; `false_confirmed_per_run` does not.

## Not done yet
Value-per-byte ranking of fine layers, retry cap, retention ladder (events are capped at `e_max`,
lowest severity dropped, with no degradation notice), ablations, dashboard, reboot handling.
The link model uses bytes, not LoRa airtime, and ACKs cost no window capacity.
