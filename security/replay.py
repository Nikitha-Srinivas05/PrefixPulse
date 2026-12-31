"""Accept each counter once. A window lets a slightly late frame through."""
WINDOW = 64


def check_and_mark(state: dict, counter: int) -> bool:
    """state: {"top": highest counter seen, "seen": bitmap below it}. False means replay."""
    top, seen = state["top"], state["seen"]
    if counter > top:
        shift = counter - top
        seen = ((seen << shift) | 1) & ((1 << WINDOW) - 1) if shift < WINDOW else 1
        top = counter
    else:
        age = top - counter
        if age >= WINDOW or seen >> age & 1:
            return False
        seen |= 1 << age
    state["top"], state["seen"] = top, seen
    return True
