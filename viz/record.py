"""Records real simulator runs for the animation. Observes only.
    python -m viz.record            # writes viz/demo.html (offline, all scenarios)
    python -m viz.record --serve    # http://localhost:8000 with live seed/channel/event controls"""
import argparse, dataclasses, json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import protocol
from common import PacketType
from config import DEFAULT
from sensor import scheduler as sch
from sensor.node import AdaptiveStrategy
from server.server import Server
from simulator.accounting import units
from simulator.retention_metrics import curve_rmse
from simulator.run_experiments import simulate
from evaluation.scenarios import CLEAN, calm, flood, levels, windows

# name: (title, capacities per contact in frames ("3+" = 3 frames then cut mid-packet) or bytes, gap s, cfg)
SCENARIOS = {
    "story": ("Full story", ["3+", 80, 80, 500, 500], 600, {}),
    "normal": ("Normal link", [500, 500, 500], 600, {}),
    "short": ("Very short windows", [44] * 8, 600, {}),
    "repeated": ("Losses and lost ACKs", [70] * 9, 600, {"packet_loss": .2, "ack_loss": .5}),
    "after_alert": ("Cut after the alert", ["1+", 500, 500], 900, {}),
    "after_l1": ("Cut after L1", ["2", 500, 500], 900, {}),
    "during_fine": ("Cut during refinements", ["4+", 500, 500], 900, {}),
    "outage": ("72 h outage, then recovery", ["2+", 500, 500], 72 * 3600, {}),
    "congestion": ("Critical event behind a backlog", [60, 100, 100, 500, 500], 600, {}),
}


def record(name="story", seed=0, capacity=None, loss=None, peak=4.3):
    title, caps, gap, over = SCENARIOS[name]
    over = dict(over, **({} if loss is None else {"packet_loss": loss}))
    cfg = dataclasses.replace(CLEAN, **over)
    parts = [calm(30), flood(peak)]
    if name == "congestion":
        parts = [calm(30), flood(3.3), calm(60), flood(peak)]
    data = levels(*parts)
    start = data[-1].t_s if name == "congestion" else data[min(58, len(data) - 1)].t_s
    data = levels(*parts, calm(max(0, (start - data[-1].t_s) // 60 + 90)))
    times = [start + i * gap for i in range(len(caps))]
    if capacity:
        caps = [capacity] * len(caps)

    def sizes(k, upto):          # the CHANNEL sizes its window; the sensor never sees this
        probe = AdaptiveStrategy(cfg)
        for r in data:
            if r.t_s <= times[0]:
                probe.on_reading(r)
        frames = probe.plan_contact(cfg.plan_limit_bytes, times[0])
        n = int(k.rstrip("+"))
        return sum(map(len, frames[:n])) + (len(frames[n]) // 2 if k.endswith("+") and n < len(frames) else 0)

    caps = [sizes(c, i) if isinstance(c, str) else c for i, c in enumerate(caps)]
    shadow, out, sent_units, ranks = Server(cfg), [], set(), []
    total = dict(bytes=0, payload=0, overhead=0, sent=0, acked=0, retx=0)
    original = sch.rank_fine_rdo

    def traced(fine, readings, known, c, trace=None):    # same function, asks for its own trace
        ranks.clear()
        return original(fine, readings, known, c, ranks)

    def tap(kind, t, node, server, **d):
        if kind != "contact":
            return
        frames, score = d["frames"], {(s.event_id, s.layer): v for s, v in ranks}
        rows = []
        for i, f in enumerate(frames):
            p = protocol.decode(f)
            layer = p.layer >> 4 if p.type == PacketType.CURVE else 0
            v = score.get((p.event_id, p.layer)) if layer >= 2 else None
            status = ("unsent" if i not in d["sent"] else "lost" if i not in d["arrived"]
                      else "refused" if i in d["deferred"] else "ok")
            retx = False
            if i in d["sent"]:
                u = units(f, t)
                retx = u <= sent_units
                sent_units.update(u)
                total["sent"] += 1
                total["bytes"] += len(f)
                total["overhead"] += cfg.overhead_bytes
                total["payload"] += len(f) - cfg.overhead_bytes
                total["retx"] += retx
            if i in d["arrived"]:
                shadow.receive(f, t)
            ev = max(shadow.alerts, key=lambda e: shadow.alerts[e][0].severity, default=None)
            gate = None
            if ev is not None:
                view, data_e = shadow.view(ev), node.events.get(ev, (None, []))[1]
                rmse = curve_rmse(view.curve, data_e) if data_e else None
                gate = dict(event=ev, stage=view.stage.name, curve=view.curve, missing=view.missing,
                            severity=view.alert.severity, peak=view.alert.peak_level_m,
                            status=view.alert.status.name, rmse=rmse)
            alert = None
            if p.type == PacketType.ALERT:    # exactly what this frame carries
                a = protocol.decode_alert(p.payload)
                alert = dict(status=a.status.name, severity=a.severity, peak=a.peak_level_m, latest=a.latest_level_m,
                             slope=a.slope_m_per_min, start=t - a.start_age_s, peakAt=t - a.peak_age_s)
            rows.append(dict(alert=alert, type=p.type.name, layer=layer, event=p.event_id, seq=p.seq, bytes=len(f),
                             status=status, retx=retx, perByte=v, gain=None if v is None else v * len(f),
                             gate=gate, totals=dict(total), duplicates=shadow.duplicates))
        if len(d["sent"]) < len(frames):
            cut = d["window"].capacity_bytes - sum(len(frames[i]) for i in d["sent"])
            total["bytes"] += cut
        total["bytes"] += len(d["ack"] or b"")
        total["acked"] += len(d["acked"])
        out.append(dict(t=t, frames=rows, acked=d["acked"], ack=bool(d["ack"]), totals=dict(total),
                        cut=len(d["sent"]) < len(frames)))
        ranks.clear()

    sch.rank_fine_rdo = traced
    try:
        node, server, account = simulate(AdaptiveStrategy, data, windows(list(zip(times, caps))), cfg, tap=tap)
    finally:
        sch.rank_fine_rdo = original
    assert server.points == shadow.points and account.total_bytes == total["bytes"]
    det = node.detector
    return dict(name=name, title=title, seed=seed, warn=cfg.l_warn, contacts=out,
                readings=[(r.t_s, round(r.level_m, 3)) for r in data],
                watch=det.watch_log, confirm=det.confirm_log)


def page(runs, live):
    html = (Path(__file__).parent / "app.html").read_text(encoding="utf-8")
    vendor = Path(__file__).parent / "vendor"    # Tabler + Chart.js, inlined so the page works offline
    html = html.replace("__DATA__", json.dumps(runs)).replace("__LIVE__", json.dumps(live))
    return (html.replace("__CSS__", (vendor / "tabler.min.css").read_text(encoding="utf-8"))
            .replace("__CHART__", (vendor / "chart.umd.js").read_text(encoding="utf-8")))


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            if url.path == "/run":
                body = json.dumps(record(q["name"], capacity=int(q["capacity"]) if q.get("capacity") else None,
                                         loss=float(q["loss"]) if q.get("loss") else None,
                                         peak=float(q.get("peak") or 4.3)))
                kind = "application/json"
            else:
                body, kind = page({n: record(n) for n in SCENARIOS}, True), "text/html; charset=utf-8"
            code = 200
        except Exception as e:
            body, kind, code = str(e), "text/plain", 400
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.end_headers()
        self.wfile.write(body.encode())


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--serve", action="store_true")
    if ap.parse_args().serve:
        print("http://localhost:8000")
        HTTPServer(("127.0.0.1", 8000), Handler).serve_forever()
    else:
        Path(__file__).with_name("demo.html").write_text(page({n: record(n) for n in SCENARIOS}, False), encoding="utf-8")
        print("wrote viz/demo.html")
