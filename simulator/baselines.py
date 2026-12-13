"""Four baselines. All send raw readings as CURVE frames, so byte costs match ours.
Same ACK bitmap as ours."""
from collections import deque
import protocol
from common import Packet, PacketType
from config import Config, DEFAULT


class Strategy:
    """Common interface so every strategy runs on identical data and windows."""
    name = "base"

    def __init__(self, cfg: Config = DEFAULT, device_id: int = 1):
        self.cfg, self.device_id = cfg, device_id
        self.buffer = deque(maxlen=cfg.buffer_capacity)    # unacked readings
        self.contact = 0
        self.in_flight = {}                                # seq -> readings sent

    def on_reading(self, reading) -> None:
        self.buffer.append(reading)

    def select(self):
        """Readings in the order this strategy wants to send them."""
        raise NotImplementedError

    def plan_contact(self, budget_bytes: int, now_s: int) -> list:
        """Return frames in send order. budget_bytes is the queue limit, not the window size."""
        self.contact = (self.contact + 1) % 256
        self.in_flight = {}
        frames, used = [], 0
        chosen = self.select()
        size = self.cfg.baseline_points_per_frame
        for i in range(0, len(chosen), size):
            group = sorted(chosen[i:i + size], key=lambda r: r.t_s)
            by_age = {now_s - r.t_s: r for r in group}
            points = [(now_s - r.t_s, max(0, round(r.level_m * 100))) for r in group]
            for chunk in protocol.split_curve(points, size):
                seq = len(frames)
                frame = protocol.encode(Packet(PacketType.CURVE, self.device_id, self.contact,
                                               seq, 0, 0, protocol.encode_curve(chunk)))
                if used + len(frame) > budget_bytes or seq >= protocol.MAX_ACK_SEQS:
                    return frames
                used += len(frame)
                frames.append(frame)
                self.in_flight[seq] = [by_age[age] for age, _ in chunk]
        return frames

    def on_ack(self, ack_bytes) -> None:
        if not ack_bytes:
            return
        _, contact, seqs = protocol.decode_ack(ack_bytes)
        if contact != self.contact:
            return
        done = {r.t_s for seq in seqs for r in self.in_flight.get(seq, [])}
        self.buffer = deque((r for r in self.buffer if r.t_s not in done),
                            maxlen=self.cfg.buffer_capacity)


class FifoStrategy(Strategy):
    name = "fifo"

    def select(self):
        return list(self.buffer)


class LatestOnlyStrategy(Strategy):
    name = "latest"

    def select(self):
        return list(self.buffer)[-1:]


class PriorityQueueStrategy(Strategy):
    """Largest deviation from the usual level first."""
    name = "priority"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.total, self.count = 0.0, 0

    def on_reading(self, reading) -> None:
        super().on_reading(reading)
        self.total += reading.level_m
        self.count += 1

    def select(self):
        mean = self.total / max(1, self.count)
        return sorted(self.buffer, key=lambda r: abs(r.level_m - mean), reverse=True)


class SendOnDeltaStrategy(Strategy):
    """Queue a reading only when it moved by sod_delta_m; send oldest first."""
    name = "send_on_delta"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.last = None

    def on_reading(self, reading) -> None:
        if self.last is None or abs(reading.level_m - self.last) >= self.cfg.sod_delta_m:
            self.last = reading.level_m
            super().on_reading(reading)

    def select(self):
        return list(self.buffer)


BASELINES = [FifoStrategy, LatestOnlyStrategy, PriorityQueueStrategy, SendOnDeltaStrategy]
