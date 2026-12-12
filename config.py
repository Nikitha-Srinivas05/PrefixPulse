"""Single source of truth for every tunable number.
All values are PLACEHOLDERS to tune, not measurements. Levels are in metres."""
import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    # --- time: every timestamp and duration is in SECONDS ---
    sample_period_s: int = 60          # baseline (matches the submitted deck)
    sensitivity_periods_s: tuple = (10, 30, 60, 300)   # sensitivity tests only
    truth_step_s: int = 10             # generator resolution; periods must be multiples

    # --- sampling and detection ---
    ewma_halflife_s: int = 60          # gives alpha = 0.5 at the 60 s baseline
    slope_window_s: int = 120          # 3 samples at the baseline
    confirm_s: int = 180               # 3 samples at the baseline
    l_warn: float = 3.0          # warning level (m)
    l_crit: float = 4.0          # critical level (m)
    s_hi: float = 0.15           # steep-rise slope that triggers EARLY (metres per minute: a rate, not a time)
    t_expire_s: int = 600        # EARLY that never confirms returns to IDLE
    quiet_s: int = 900           # time below warn to close an event
    hysteresis_m: float = 0.2
    merge_gap_s: int = 1200      # events closer than this are merged
    sev_crit: float = 1.0
    sev_warn: float = 0.6
    sev_early: float = 0.3

    # --- curve compression (vertical error, metres) ---
    eps_coarse: float = 0.30
    eps_mid: float = 0.10
    eps_fine: float = 0.03
    near_threshold_band: float = 0.5   # +/- around l_warn counts as the danger zone
    eps_near_factor: float = 0.5       # halve epsilon inside the zone
    max_points_per_packet: int = 8
    background_max_points: int = 8

    # --- protocol (bytes) ---
    max_frame_bytes: int = 50
    header_bytes: int = 6
    crc_bytes: int = 2

    # --- scheduler ---
    routine_reserve: float = 0.15
    retry_cap: int = 3
    freshness_tau_s: float = 7200.0
    freshness_floor: float = 0.5       # floor for protected events
    zone_weight: float = 2.0

    # --- retention ---
    buffer_capacity: int = 1440        # raw readings: fixed memory (24 h at 60 s)
    bin_min_s: int = 300               # shortest min/max/last bin
    background_span_s: int = 3600      # quiet history in a background summary
    e_max: int = 8                     # max stored events
    pressure_threshold: float = 0.9

    # --- channel / experiments ---
    window_gap_mean_s: float = 7200.0
    window_dur_s: tuple = (2.0, 10.0)
    budgets: tuple = (40, 60, 100, 150, 300)   # bytes per window, whole frames
    packet_loss: float = 0.05
    ack_loss: float = 0.20
    long_outage_s: int = 72 * 3600
    n_seeds: int = 200

    def __post_init__(self):
        if self.sample_period_s <= 0 or self.sample_period_s % self.truth_step_s:
            raise ValueError("sample_period_s must be a positive multiple of truth_step_s")

    # Derived per sampling interval, so detector timing stays comparable across intervals
    @property
    def ewma_alpha(self) -> float:
        return 1.0 - 0.5 ** (self.sample_period_s / self.ewma_halflife_s)

    @property
    def k_confirm(self) -> int:
        return max(2, math.ceil(self.confirm_s / self.sample_period_s))

    @property
    def slope_samples(self) -> int:
        return max(2, self.slope_window_s // self.sample_period_s + 1)

    @property
    def bin_s(self) -> int:
        return max(self.bin_min_s, 5 * self.sample_period_s)

    @property
    def overhead_bytes(self) -> int:
        return self.header_bytes + self.crc_bytes

    @property
    def max_payload_bytes(self) -> int:
        return self.max_frame_bytes - self.overhead_bytes


DEFAULT = Config()
