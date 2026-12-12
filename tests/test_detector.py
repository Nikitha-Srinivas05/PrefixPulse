import dataclasses
import pytest
from common import Reading, EventStatus
from config import DEFAULT
from sensor.detector import EventDetector


def feed(levels_at, seconds, period=60):
    det = EventDetector(dataclasses.replace(DEFAULT, sample_period_s=period))
    seen = []
    for t in range(0, seconds, period):
        seen += [(t, e.status, e.id) for e in det.update(Reading(t, levels_at(t)))]
    return det, seen


@pytest.mark.parametrize("period", [10, 30, 60, 300])
def test_sustained_rise_confirms(period):
    det, seen = feed(lambda t: 2.0 if t < 1800 else 3.5, 3600, period)
    early = next(t for t, s, _ in seen if s == EventStatus.EARLY)
    confirmed = next(t for t, s, _ in seen if s == EventStatus.CONFIRMED)
    assert early == 1800
    assert confirmed - early == {10: 170, 30: 150, 60: 120, 300: 300}[period]


def test_flat_water_is_silent():
    assert feed(lambda t: 2.0, 7200)[1] == []


def test_single_spike_never_confirms():
    det, seen = feed(lambda t: 3.5 if t == 1800 else 2.0, 3600)
    assert all(s != EventStatus.CONFIRMED for _, s, _ in seen)
    assert len(det.watches) == 1 and det.watches[0].peak_level_m == 3.5 and det.confirmed == []


def test_close_rises_merge_into_one_event():
    # second rise starts 960 s after the first ends: closed, but inside the merge gap
    up = lambda t: 3.5 if 1800 <= t < 2400 or 3300 <= t < 3900 else 2.0
    _, seen = feed(up, 7200)
    assert {i for _, _, i in seen} == {1}


def test_one_noisy_reading_does_not_block_confirmation():
    levels = {1800: 3.1, 1860: 2.0, 1920: 3.1, 1980: 3.1}
    det, _ = feed(lambda t: levels.get(t, 2.0), 2100)
    assert [e.confirmed_t_s for e in det.confirmed] == [1980]


def test_fluctuation_above_recovery_keeps_one_watch():
    # touches the warning level once, then hovers between recovery (2.8) and warning (3.0)
    det, seen = feed(lambda t: 2.0 if t < 1800 else (3.05 if t == 1800 else 2.9), 5400)
    assert {i for _, _, i in seen} == {1}
    assert det.current.status == EventStatus.EARLY and det.watches == []


def run(samples):
    det = EventDetector()
    for t, x in samples:
        det.update(Reading(t, x))
    return det


def test_data_gap_cannot_confirm_a_watch():
    det = run([(0, 3.5), (7200, 3.5)])
    assert det.confirmed == [] and det.current.status == EventStatus.EARLY


def test_fast_burst_cannot_confirm_before_the_time_span():
    det = run([(t, 3.5) for t in range(0, 30, 5)])
    assert det.confirmed == []


def test_irregular_sampling_still_confirms():
    det = run([(0, 3.5), (45, 3.5), (130, 3.5), (200, 3.5)])
    assert [t for t, _ in det.confirm_log] == [130]


def test_spike_after_a_closed_event_stays_a_watch():
    levels = lambda t: 3.5 if 600 <= t < 1200 or t == 2400 else 2.0
    det = run([(t, levels(t)) for t in range(0, 3600, 60)])
    assert len(det.confirm_log) == 1 and len(det.watch_log) == 2
    assert det.current is None and det.confirmed[0].status == EventStatus.CLOSED


def test_out_of_order_reading_is_rejected():
    with pytest.raises(ValueError):
        run([(60, 2.0), (60, 2.1)])
