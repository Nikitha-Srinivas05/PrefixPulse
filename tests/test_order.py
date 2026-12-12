from config import DEFAULT
from sensor.scheduler import priority_order, build_queue, fairness_due

A, C, F, B = [b"a" * 23], [b"c" * 44], [b"f" * 44, b"g" * 44, b"h" * 44], [b"z" * 40]


def test_strict_order():
    assert priority_order(A, C, F, B) == A + C + F + B


def test_background_never_moves_ahead_of_fine():
    for due in (False, True):
        q = build_queue(A, C, F, B, due, 500)
        assert q == A + C + F + B


def test_fairness_turn_keeps_a_queue_slot_at_the_tail():
    # limit holds alert + coarse + 3 fine exactly, so background only fits on a due turn
    limit = 23 + 44 * 4
    assert build_queue(A, C, F, B, False, limit) == A + C + F
    assert build_queue(A, C, F, B, True, limit) == A + C + F[:2] + B


def test_queue_respects_limit_and_order():
    q = build_queue(A, C, F, B, True, 120)
    assert q == A + C + B and sum(map(len, q)) <= 120


def test_fairness_due_after_n_contacts():
    n = DEFAULT.routine_every_n_contacts
    assert not fairness_due(n - 1) and fairness_due(n)
