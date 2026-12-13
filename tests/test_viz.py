import pytest
from viz.record import SCENARIOS, record


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_recording_matches_simulator_and_is_reproducible(name):
    a = record(name)                       # record() asserts gateway points and bytes match
    assert a == record(name) and a["contacts"]
    for c in a["contacts"]:
        assert c["ack"] or not c["acked"]
        for f in c["frames"]:
            if f["gate"] and f["gate"]["stage"] == "COMPLETE":
                assert not f["gate"]["missing"]


def test_story_shows_cut_then_completion():
    r = record("story")
    assert r["contacts"][0]["cut"]
    assert r["contacts"][-1]["frames"][-1]["gate"]["stage"] == "COMPLETE"
