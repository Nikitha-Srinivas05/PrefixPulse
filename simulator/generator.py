from config import Config, DEFAULT


def generate_scenario(seed: int, cfg: Config = DEFAULT):
    """Return (readings, truth). Truth holds event onsets, threshold-crossing times, peaks, full curve. All times in seconds.
    Build the curve every truth_step_s, then sample every sample_period_s, so every interval
    sees the same events.
    Shapes: flash flood, slow rise, short surge, single-sample false spike, overlapping events."""
    raise NotImplementedError  # Phase 1, Member 1
