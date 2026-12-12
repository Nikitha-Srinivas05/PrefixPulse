"""Event detector. One reading in, list of changed events out. All times in seconds."""
from collections import deque
from typing import List
from common import Reading, Event, EventStatus
from config import Config, DEFAULT


class EventDetector:
    """Time-window persistence.

    surge condition : level >= l_warn, or a steep rise that has not already fallen back
    EARLY watch     : opens on the first reading that meets the condition
    CONFIRMED       : in the rolling time window, the share of readings meeting the condition
                      reaches confirm_fraction. The watch must also span enough time and hold
                      enough surge readings, so a burst or a data gap cannot confirm it
    recovery        : a watch or event is held until the level is under the recovery level

    Uses timestamps only, so it works at any sampling rate and with missed readings."""

    def __init__(self, cfg: Config = DEFAULT):
        self.cfg = cfg
        self.smooth = None
        self.last_t_s = None
        self.history = deque()     # (t_s, smoothed level) covering slope_window_s
        self.window = deque()      # (t_s, met surge condition) covering the confirm window
        self.current = None        # the open watch or event, if any
        self.watch_t_s = None      # when the current watch opened (or re-opened)
        self.last_active_s = 0     # last time the open event was still "alive"
        self.last_closed = None    # confirmed event that a new rise may merge into
        self.watch_log = []        # (t_s, event_id) for every EARLY watch raised
        self.confirm_log = []      # (t_s, event_id) for every confirmation
        self.watches = []          # closed watches that never confirmed (peak-hold records)
        self.confirmed = []        # every event that reached CONFIRMED
        self.next_id = 1

    def _severity(self, ev: Event) -> float:
        cfg = self.cfg
        if ev.status == EventStatus.EARLY:
            return cfg.sev_early
        if ev.peak_level_m >= cfg.l_crit:
            return cfg.sev_crit
        return cfg.sev_warn if ev.peak_level_m >= cfg.l_warn else cfg.sev_early

    def _observe(self, t, x):
        """Update the smoothed level and return (slope in m/min, surge condition, gap_s)."""
        cfg = self.cfg
        if self.last_t_s is not None and t <= self.last_t_s:
            raise ValueError("readings must arrive in increasing time order")
        dt = cfg.sample_period_s if self.last_t_s is None else t - self.last_t_s
        self.last_t_s = t
        a = cfg.ewma_alpha(dt)
        self.smooth = x if self.smooth is None else a * x + (1 - a) * self.smooth
        self.history.append((t, self.smooth))
        # keep the newest point that is at least slope_window_s old as the far end
        while len(self.history) > 2 and self.history[1][0] <= t - cfg.slope_window_s:
            self.history.popleft()
        t0, s0 = self.history[0]
        slope = (self.smooth - s0) / (t - t0) * 60 if t > t0 else 0.0
        # "x >= smooth" means the raw level has not already fallen back (rejects spikes)
        cond = x >= cfg.l_warn or (slope >= cfg.s_hi and x >= self.smooth)
        self.window.append((t, cond))
        while self.window[0][0] <= t - cfg.window_s:
            self.window.popleft()
        return slope, cond, dt

    def _persisted(self, t, dt) -> bool:
        cfg = self.cfg
        hits = sum(c for _, c in self.window)
        # one reading stands for at most one nominal period, so gaps add no evidence
        span = t - self.watch_t_s + min(dt, cfg.sample_period_s)
        return (span >= cfg.confirm_span_s - 1e-9 and hits >= cfg.min_hits
                and hits / len(self.window) >= cfg.confirm_fraction - 1e-9)

    def update(self, reading: Reading) -> List[Event]:
        """Feed one reading; return events whose state changed or that were created."""
        cfg, t, x = self.cfg, reading.t_s, reading.level_m
        slope, cond, dt = self._observe(t, x)
        recovered = x < cfg.recovery_level_m

        ev = self.current
        if ev is None:
            return [self._open(t, x, slope)] if cond else []

        changed = False
        ev.slope_m_per_min = slope
        if x >= ev.peak_level_m + cfg.version_step_m:
            ev.peak_t_s, ev.peak_level_m, changed = t, x, True

        if ev.status == EventStatus.EARLY:
            if cond and self._persisted(t, dt):
                ev.status, changed = EventStatus.CONFIRMED, True
                self.confirm_log.append((t, ev.id))
                if ev.confirmed_t_s is None:          # not a re-confirmed merged event
                    ev.confirmed_t_s = t
                    self.confirmed.append(ev)
                self.last_active_s = t
            elif recovered and not any(c for _, c in self.window):
                ev.status, ev.end_t_s, changed = EventStatus.CLOSED, t, True
                if ev.confirmed_t_s is None:
                    self.watches.append(ev)
                else:                                 # re-rise that came to nothing
                    ev.end_t_s, self.last_closed = self.last_active_s, ev
                self.current = None
        else:
            if ev.status == EventStatus.CONFIRMED:
                ev.status, changed = EventStatus.ACTIVE, True
            if cond or not recovered:
                self.last_active_s = t
            elif t - self.last_active_s >= cfg.quiet_s:
                ev.status, ev.end_t_s = EventStatus.CLOSED, self.last_active_s
                self.last_closed, self.current, changed = ev, None, True

        if not changed:
            return []
        if ev.status != EventStatus.CLOSED:
            # a re-opened confirmed event keeps the severity it had already earned
            ev.severity = max(self._severity(ev), ev.severity if ev.confirmed_t_s else 0)
        ev.version += 1
        return [ev]

    def _open(self, t, x, slope) -> Event:
        """Always start as an EARLY watch, including a re-rise inside the merge gap (same id),
        so a single spike can never re-activate an old event."""
        self.watch_t_s = t
        old = self.last_closed
        if old is not None and t - old.end_t_s < self.cfg.merge_gap_s:
            self.last_active_s = old.end_t_s
            old.status, old.end_t_s, old.version = EventStatus.EARLY, None, old.version + 1
            if x > old.peak_level_m:
                old.peak_t_s, old.peak_level_m = t, x
            old.slope_m_per_min = slope
            self.current, self.last_closed = old, None
            ev = old
        else:
            ev = Event(self.next_id, EventStatus.EARLY, t, t, x, slope, self.cfg.sev_early)
            self.next_id = self.next_id % 255 + 1   # one byte on the wire
            self.current = ev
        self.watch_log.append((t, ev.id))
        return ev
