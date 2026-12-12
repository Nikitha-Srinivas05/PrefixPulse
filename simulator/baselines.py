class Strategy:
    """Common interface so every strategy runs on identical data and windows."""
    name = "base"

    def on_reading(self, reading) -> None:
        raise NotImplementedError

    def plan_contact(self, budget_bytes: int, now_s: int) -> list:
        """Return a list of frames (bytes) to send, in order."""
        raise NotImplementedError

    def on_ack(self, ack_bytes) -> None:
        pass


# Raw readings go out as CURVE payloads, so baselines pay the same byte costs as ours.
# Phase 1, Member 1: FifoStrategy, LatestOnlyStrategy, PriorityQueueStrategy, SendOnDeltaStrategy
