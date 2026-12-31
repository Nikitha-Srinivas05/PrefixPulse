from simulator.attack_run import run
from simulator.multi import REQUEST_B, STARVE, jain, schedule


def test_attacks_restarts_and_key_change_do_not_alter_the_result():
    clean, hostile = run(False), run(True)
    assert hostile["blocked"] == hostile["tried"] and len(hostile["tried"]) == 6
    assert clean["final"] == hostile["final"]
    assert any("both restarted" in r["notes"] for r in hostile["log"])


def frame(kind, layer=0, size=20):
    return bytes([kind << 4, 1, 0, 0, 0, layer << 4]) + bytes(size - 6)


ALERT, FINE = frame(1), frame(3, 2)


def test_window_is_never_overfilled():
    queues = {1: [ALERT] * 5, 2: [ALERT] * 5}
    out = schedule("round_robin", queues, 100, {1: 0, 2: 0}, {1: 0, 2: 0}, 1)
    assert sum(len(f) for _, f in out) + 2 * REQUEST_B <= 100
    assert [d for d, _ in out] == [1, 2, 1]


def test_priority_takes_alerts_first_and_lifts_a_starved_sensor():
    queues = {1: [FINE, FINE], 2: [ALERT]}
    assert schedule("priority", queues, 500, {1: 0, 2: 99}, {1: 0, 2: 0}, 1)[0][0] == 2
    queues = {1: [frame(3, 1)], 2: [FINE]}
    assert schedule("priority", queues, 500, {1: 0, 2: 99}, {1: 0, 2: 0}, 1)[0][0] == 1
    assert schedule("priority", queues, 500, {1: 99, 2: 0}, {1: 0, 2: STARVE}, 1)[0][0] == 2


def test_own_turn_and_fairness_index():
    queues = {1: [ALERT], 2: [ALERT]}
    assert [d for d, _ in schedule("own_turn", queues, 100, {1: 0, 2: 0}, {1: 0, 2: 0}, 2)] == [2]
    assert jain([5, 5]) == 1.0 and jain([10, 0]) == 0.5
