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


def frame_size(spec, cfg: Config = DEFAULT) -> int:
    return len(spec.payload) + cfg.overhead_bytes


def plan_contact_fixed(budget_bytes: int, alerts, coarse, fine, background, due: bool,
                       cfg: Config = DEFAULT) -> list:
    """Fixed order: alert/status, L1, L2, L3, background. No value computation.
    budget_bytes is the sender's queue limit; the window size is unknown."""
    return build_queue(alerts, coarse, fine, background, due, budget_bytes,
                       size=lambda spec: frame_size(spec, cfg))


def plan_contact_greedy(*args, **kwargs):
    """Fine refinements ranked by value/bytes, parents first."""
    raise NotImplementedError  # Phase 3
