"""CP1 smoke run:  python -m simulator.demo_detector
Shows detector output and what each baseline gets through. Not a result for the slides."""
import protocol
from config import DEFAULT
from sensor.detector import EventDetector
from simulator.baselines import BASELINES
from simulator.channel import generate_windows, deliver, ack_survives
from simulator.generator import generate_scenario, HORIZON_S
from simulator.metrics import detection_summary


def run(cls, readings, windows, cfg=DEFAULT):
    s, next_i, frames_in, spent = cls(cfg), 0, 0, 0
    for w in windows:
        while next_i < len(readings) and readings[next_i].t_s <= w.start_s:
            s.on_reading(readings[next_i])
            next_i += 1
        arrived, used = deliver(s.plan_contact(cfg.plan_limit_bytes, w.start_s), w, cfg)
        frames_in += len(arrived)
        spent += used
        if ack_survives(w, cfg):
            s.on_ack(protocol.encode_ack(1, s.contact, [protocol.decode(f).seq for f in arrived]))
    return frames_in, spent


def main(seed=1):
    readings, truth = generate_scenario(seed)
    windows = list(generate_windows(seed, HORIZON_S, 100))
    det, seen = EventDetector(), {}
    for r in readings:
        for ev in det.update(r):
            seen[(ev.id, ev.start_t_s)] = ev
    print("true events :", [(e.shape, e.crossing_s) for e in truth.events], "spikes:", truth.spikes)
    print("detected    :", [(e.id, e.start_t_s, round(e.peak_level_m, 2),
                             "confirmed" if e.confirmed_t_s is not None else "watch only")
                            for e in seen.values()])
    for kind, score in detection_summary((det.watch_log, det.confirm_log), truth).items():
        print(f"  {kind:9s} {score}")
    print(f"{len(windows)} windows, mean capacity 100 B")
    for cls in BASELINES:
        print(f"  {cls.name:14s} frames/bytes: {run(cls, readings, windows)}")


if __name__ == "__main__":
    main()
