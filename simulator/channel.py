from config import Config, DEFAULT


def generate_windows(seed: int, horizon_s: int, budget_bytes: int, cfg: Config = DEFAULT):
    """Yield (start_s, budget_bytes) contact windows with random gaps, long outages, loss and cut-off flags.
    Windows must not depend on sample_period_s: same seed, same windows."""
    raise NotImplementedError  # Phase 1, Member 1
