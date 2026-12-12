class ResumeState:
    """Tracks item states; applies ACKs; re-queues SENT_UNACKED; survives 'reboot' as all-unacked."""
    def apply_ack(self, ack_bytes: bytes) -> None:
        raise NotImplementedError  # Phase 3, Member 2
