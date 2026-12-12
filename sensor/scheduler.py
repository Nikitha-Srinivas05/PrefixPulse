from typing import List
from common import Packet
from config import Config, DEFAULT


def plan_contact_fixed(budget_bytes: int, now_s: int, store, cfg: Config = DEFAULT) -> List[Packet]:
    """Fixed template: ALERT, L1, STATUS, L2, BACKGROUND, L3. No value computation."""
    raise NotImplementedError  # Phase 2, Member 2


def plan_contact_greedy(budget_bytes: int, now_s: int, store, cfg: Config = DEFAULT) -> List[Packet]:
    """Stage 1 mandatory items, then greedy value/bytes with precedence. A heuristic."""
    raise NotImplementedError  # Phase 3, Member 2
