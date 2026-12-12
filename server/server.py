from typing import Optional


class Server:
    """Decode, dedupe by item key, reconstruct curves, raise watch/alert, build ACK."""
    def receive(self, frame: bytes, t_s: int) -> Optional[bytes]:
        """Process one frame at sim time t_s (seconds). Return ACK bytes when appropriate, else None."""
        raise NotImplementedError  # Phase 2, Member 1

    def reconstruct(self, event_id: int):
        """Return (curve, error_band) from the best layers received."""
        raise NotImplementedError  # Phase 2, Member 1
