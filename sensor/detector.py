from typing import List
from common import Reading, Event
from config import Config, DEFAULT


class EventDetector:
    """EARLY on danger level or steep slope; CONFIRMED after k samples; keeps peak-hold records."""
    def __init__(self, cfg: Config = DEFAULT):
        self.cfg = cfg

    def update(self, reading: Reading) -> List[Event]:
        """Feed one reading; return events whose state changed or that were created."""
        raise NotImplementedError  # Phase 1, Member 2
