from config import Config, DEFAULT


class RetentionManager:
    """Degradation ladder: drop ACKED, downsample quiet data, degrade events, never silently."""
    def __init__(self, cfg: Config = DEFAULT):
        self.cfg = cfg

    def enforce(self, store) -> None:
        raise NotImplementedError  # Phase 4, Member 2
