from typing import List
from common import Packet
from config import Config, DEFAULT


def fairness_due(contacts_since_background_ack: int, cfg: Config = DEFAULT) -> bool:
    return contacts_since_background_ack >= cfg.routine_every_n_contacts


def priority_order(alerts, coarse, fine, background) -> list:
    """Strict order, always: alert, coarse, fine, background."""
    return list(alerts) + list(coarse) + list(fine) + list(background)


def build_queue(alerts, coarse, fine, background, due: bool,
                limit_bytes: int, size=len) -> list:
    """Frames to queue, in send order, within the sender's OWN queue limit (not the window,
    which it never knows). On a fairness turn, room for one background frame is held at the
    tail, so a long fine backlog cannot push it out of the queue. It is never moved ahead of
    alert, coarse or fine: fairness gives it an opportunity, not a guaranteed delivery."""
    background = list(background)
    held = size(background[0]) if due and background else 0
    queue, used = [], 0
    for frame in priority_order(alerts, coarse, fine, []):
        if used + size(frame) > limit_bytes - held:
            break
        queue.append(frame)
        used += size(frame)
    for frame in background:
        if used + size(frame) > limit_bytes:
            break
        queue.append(frame)
        used += size(frame)
    return queue


def plan_contact_fixed(budget_bytes: int, now_s: int, store, cfg: Config = DEFAULT) -> List[Packet]:
    """build_queue() with refinements in fixed order (L2 then L3). No value computation.
    budget_bytes is the queue limit; the window size is unknown to the sender."""
    raise NotImplementedError  # Phase 2, Member 2


def plan_contact_greedy(budget_bytes: int, now_s: int, store, cfg: Config = DEFAULT) -> List[Packet]:
    """build_queue() with fine refinements ranked by value/bytes, parents first. A heuristic."""
    raise NotImplementedError  # Phase 3, Member 2
