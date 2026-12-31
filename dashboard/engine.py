"""Steps simulator.multi.run one contact window at a time (same seeds, same RNG draws)."""
import hashlib, random
from config import DEFAULT as cfg
from security.crypto import COUNTER, TAG
from security.endpoints import SecureGateway, SecureSensor
from sensor.node import AdaptiveStrategy
from server.server import Server
from simulator import multi
from simulator.channel import generate_windows
from simulator.generator import HORIZON_S, generate_scenario

class Sim:
    def __init__(self, n=3, policy="priority", budget=100, seed=0):
        self.n, self.policy, self.budget, self.seed = n, policy, budget, seed
        ids = self.ids = list(range(1, n + 1))
        self.data = {d: generate_scenario(seed * 100 + d, cfg)[0] for d in ids}
        keys = {d: hashlib.sha256(f"sim-{seed}-{d}".encode()).digest()[:16] for d in ids}
        self.sensors = {d: SecureSensor(AdaptiveStrategy(cfg, device_id=d), keys[d]) for d in ids}
        self.gw = SecureGateway({d: Server(cfg) for d in ids}, keys)
        self.windows = generate_windows(seed, HORIZON_S, budget, cfg)
        self.index, self.served, self.waited = (dict.fromkeys(ids, 0) for _ in range(3))
        self.stat = {d: dict(sent=0, acked=0, lost=0, deferred=0, retries=0, last_ack=None) for d in ids}
        self.seen, self.last_frame, self.queue = set(), {}, {d: [] for d in ids}
        self.history, self.done, self.log = [], False, []
        self.life, self.frame_key = {}, {}
        self.outage, self.detected = 0, {}

    def step(self):
        w = next(self.windows, None)
        if w is None:
            self.done = True
            return []
        queues = {}
        for d in self.ids:
            r = self.data[d]
            while self.index[d] < len(r) and r[self.index[d]].t_s <= w.start_s:
                self.sensors[d].on_reading(r[self.index[d]])
                for eid, (event, _) in self.sensors[d].node.events.items():
                    self.detected.setdefault((d, eid), (r[self.index[d]].t_s, event.severity))
                self.index[d] += 1
            queues[d] = self.sensors[d].plan_contact(cfg.plan_limit_bytes, w.start_s)
        items = {}
        for d, q in queues.items():
            res = self.sensors[d].node.resume
            for i, f in enumerate(q):
                items[f] = dict(id=f"{d}-{self.sensors[d].counter - len(q) + i + 1}", device=d, seq=i,
                    cls=multi.frame_class(f), bytes=len(f), event=res.in_flight[i][1],
                    kind=res.in_flight[i][0], key=res.in_flight[i][3], status="deferred", retry=False, window=w.index)
        order = multi.schedule(self.policy, queues, w.capacity_bytes, self.served, self.waited, self.ids[w.index % self.n])
        before = dict(self.served), dict(self.waited)
        rng = {d: random.Random(f"loss-{self.seed}-{w.index}-{d}") for d in self.ids}
        acks, heard, events = {}, set(), []
        down = self.outage > 0
        self.outage = max(0, self.outage - 1)
        for turn, (d, f) in enumerate(order):
            it, s = items[f], self.stat[d]
            it["retry"] = (d, it["key"]) in self.seen
            self.seen.add((d, it["key"]))
            self.served[d] += len(f); heard.add(d)
            s["sent"] += 1; s["retries"] += it["retry"]; it["turn"] = turn + 1
            if rng[d].random() < cfg.packet_loss or down:
                it["status"] = "lost"; s["lost"] += 1
                continue
            ack = self.gw.receive(f, w.start_s)
            it["status"] = "received" if ack else "rejected"
            self.last_frame[d] = f
            acks[d] = ack or acks.get(d)
        for d in self.ids:
            self.waited[d] = 0 if d in heard else self.waited[d] + 1
            if acks.get(d) and random.Random(f"ack-{self.seed}-{w.index}-{d}").random() >= cfg.ack_loss:
                if self.sensors[d].on_ack(acks[d]):
                    self.stat[d]["last_ack"] = w.start_s
                    states = self.sensors[d].node.resume.states
                    for it in items.values():
                        if it["device"] == d and states.get(it["key"]) and states[it["key"]].value == "acked":
                            it["status"] = "acked"; self.stat[d]["acked"] += 1
        for d in self.ids:
            self.queue[d] = [self._public(i) for i in items.values() if i["device"] == d]
            self.stat[d]["deferred"] += sum(i["status"] == "deferred" for i in self.queue[d])
        owner = self.ids[w.index % self.n]
        for i in items.values():
            d = i["device"]
            i["t"] = w.start_s
            if "turn" in i:
                why = f"priority class {i['cls']}, {before[0][d]} B served earlier, unheard {before[1][d]} windows"
                if self.policy == "priority" and before[1][d] >= multi.STARVE:
                    why += " (starvation lift available)"
                if self.policy == "round_robin":
                    why = "one frame per sensor in rotation"
                if self.policy == "own_turn":
                    why = f"window belongs to sensor {owner}"
            elif self.policy == "own_turn" and d != owner:
                why = f"window belongs to sensor {owner}"
            else:
                why = "not granted before the window filled"
            i["reason"] = why
        for i in items.values():
            k = (i["device"], i["key"])
            self.frame_key[i["id"]] = k
            steps = self.life.setdefault(k, [])
            state = i["status"]
            if state == "deferred" and steps and steps[-1]["state"] == "deferred":
                steps[-1].update(windows=steps[-1]["windows"] + 1, frame=i["id"], reason=i["reason"])
            else:
                steps.append(dict(state=state, window=w.index, t=w.start_s, frame=i["id"],
                                  retry=i["retry"], reason=i["reason"], windows=1))
        current = {(i["device"], i["key"]) for i in items.values()}
        for (d, key), steps in self.life.items():
            seen = self.sensors[d].node.resume.states.get(key)
            if (d, key) not in current and seen and seen.value == "acked" and steps[-1]["state"] != "acked":
                steps.append(dict(state="acked", window=w.index, t=w.start_s, frame=steps[-1]["frame"],
                                  retry=False, reason="covered by a later acknowledgement", windows=1))
        self.log = (self.log + [self._public(i) for i in items.values() if "turn" in i])[-500:]
        events = sorted(self.queue_all(), key=lambda i: i.get("turn", 999))
        used = sum(len(f) for _, f in order)
        req = 0 if self.policy == "own_turn" else multi.REQUEST_B * sum(bool(q) for q in queues.values())
        self.history = (self.history + [dict(index=w.index, t=w.start_s, capacity=w.capacity_bytes,
                        frames=used, requests=req, sent=sum(s["sent"] for s in self.stat.values()),
                        acked=sum(s["acked"] for s in self.stat.values()),
                        items=len(self.life), delivered=self.delivered())])[-60:]
        return events

    @staticmethod
    def _public(i):
        return {k: v for k, v in i.items() if k != "key"}

    def queue_all(self):
        return [i for q in self.queue.values() for i in q]

    def lifecycle(self, frame):
        return self.life.get(self.frame_key.get(frame), [])

    def delivered(self):
        return sum(any(x["state"] == "acked" for x in s) for s in self.life.values())

    def ack_minutes(self):
        waits = sorted(next(x["t"] for x in s if x["state"] == "acked") - s[0]["t"]
                       for s in self.life.values() if any(x["state"] == "acked" for x in s))
        return round(waits[len(waits) // 2] / 60, 1) if waits else None

    def timeline(self, device):
        rows = [dict(t=x["t"], what=x["state"], detail=f"frame {x['frame']}")
                for (d, _), steps in self.life.items() if d == device for x in steps]
        rows += [dict(t=t, what="security", detail=r) for t, d, r in self.gw.events if d == device]
        rows += [dict(t=t, what="event detected", detail=f"event {eid}, severity {sev:.2f} at detection")
                 for (d, eid), (t, sev) in self.detected.items() if d == device]
        rows += [dict(t=s[0]["t"], what="item first planned", detail=f"frame {s[0]['frame']}")
                 for (d, _), s in self.life.items() if d == device]
        return sorted(rows, key=lambda r: r["t"], reverse=True)[:40]

    def prefix(self, device):
        out = []
        server, node = self.gw.servers[device], self.sensors[device].node
        for eid, (_, readings) in node.events.items():
            v = server.view(eid)
            out.append(dict(event=eid, stage=v.stage.name, bound_m=v.bound_m,
                missing=list(v.missing), sensed=[(r.t_s, r.level_m) for r in readings], rebuilt=list(v.curve)))
        return out

    def attack(self, device, kind):
        f = self.last_frame.get(device)
        if f:
            if kind == "tamper":
                f = f[:-1] + bytes([f[-1] ^ 1])
            self.gw.receive(f, self.history[-1]["t"])

    def snapshot(self):
        devices = []
        for d in self.ids:
            r = self.data[d][max(0, self.index[d] - 60):self.index[d]]
            devices.append(dict(id=d, **self.stat[d], levels=[x.level_m for x in r], bytes=self.served[d],
                queue=self.queue[d], points=len(self.gw.servers[d].points),
                events=[dict(id=e.id, status=e.status.value, severity=round(e.severity, 2))
                        for e, _ in self.sensors[d].node.events.values()]))
        return dict(items=len(self.life), delivered=self.delivered(), ack_minutes=self.ack_minutes(), outage=self.outage, security_bytes=(COUNTER + TAG) * sum(s["sent"] for s in self.stat.values()), n=self.n, policy=self.policy, budget=self.budget, seed=self.seed, done=self.done,
            devices=devices, windows=self.history, jain_bytes=round(multi.jain(list(self.served.values())), 3),
            security=[dict(t=t, device=d, reason=r) for t, d, r in self.gw.events[-30:]])
