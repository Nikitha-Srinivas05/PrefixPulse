from typing import List
from common import Event, Item
from config import Config, DEFAULT


def build_items(event: Event, readings, cfg: Config = DEFAULT) -> List[Item]:
    """ALERT/STATUS header, curve layers L1..L3 (Douglas-Peucker, explicit peak), parents set."""
    raise NotImplementedError  # Phase 2, Member 2


def build_background(readings, cfg: Config = DEFAULT) -> Item:
    raise NotImplementedError  # Phase 2, Member 2
