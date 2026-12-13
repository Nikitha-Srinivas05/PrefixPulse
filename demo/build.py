"""Builds demo/demo.html (offline, no server) from the real sensor and gateway code.
    python -m demo.build"""
import base64
import dataclasses
import json
from pathlib import Path

import protocol
from config import DEFAULT
from sensor.node import OurStrategy
from server.server import Server
from simulator.baselines import FifoStrategy
from simulator.prefix_test import CFG, make, storm

DATA = storm()
NOW = DATA[-1].t_s
NAMES = {1: "alert", 3: "coarse curve", 5: "degradation note", 4: "background"}
FINE = {2: "detail L2", 3: "detail L3"}


def label(frame):
    p = protocol.decode(frame)
    if p.type == 3 and p.layer >> 4 > 1:
        return FINE[p.layer >> 4]
    return NAMES.get(int(p.type), "status")


def snap(server):
    v = server.view(1)
    return {"stage": v.stage.name, "curve": [[t / 60, y] for t, y in v.curve],
            "missing": [m.replace("_", " ") for m in v.missing], "alert": v.alert is not None}


def give(server, frames, now=NOW):
    ack = None
    for f in frames:
        ack = server.receive(f, now) or ack
    return ack


def cuts():
    frames = make(OurStrategy, DATA).plan_contact(500, NOW)
    fifo = make(FifoStrategy, DATA).plan_contact(500, NOW)
    steps, used = [], 0
    for k in range(len(frames) + 1):
        ours, theirs, spent, n = Server(CFG), Server(CFG), 0, 0
        give(ours, frames[:k])
        used = sum(map(len, frames[:k]))
        for f in fifo:                    # FIFO gets the same number of bytes
            if spent + len(f) > used:
                break
            spent, n = spent + len(f), n + 1
        give(theirs, fifo[:n])
        steps.append({**snap(ours), "bytes": used,
                      "fifo": [[t / 60, y] for t, y in sorted(theirs.points.items())]})
    return [[label(f), len(f)] for f in frames], steps


def lost_ack():
    node, server = make(OurStrategy, DATA), Server(CFG)
    first = node.plan_contact(500, NOW)
    give(server, first)                   # ACK never reaches the sensor
    before = snap(server)
    second = node.plan_contact(500, NOW + 600)
    node.on_ack(give(server, second, NOW + 600))
    return {"first": len(first), "again": len(second), "duplicates": server.duplicates,
            "same": before["curve"] == snap(server)["curve"], "stage": snap(server)["stage"]}


def full_buffer():
    cfg = dataclasses.replace(CFG, buffer_capacity=14)     # shrunk to force pressure
    node, server = make(OurStrategy, DATA, cfg), Server(cfg)
    give(server, node.plan_contact(500, NOW))
    return {**snap(server), "log": [a.replace("_", " ") for _, a in node.retention.log]}


PAGE = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>PrefixPulse: the short window</title>
<style>
:root{--bg:#eef3f4;--ink:#10262f;--mute:#56707a;--water:#0b7285;--warn:#c2620a;--line:#c5d5d9;color-scheme:light}
@media(prefers-color-scheme:dark){:root{--bg:#0e1d24;--ink:#e3eef1;--mute:#93abb3;--water:#4cc3d9;--warn:#f0a04b;--line:#2b454f;color-scheme:dark}}
body{margin:0 auto;max-width:900px;padding:20px;background:var(--bg);color:var(--ink);font:16px/1.5 "Segoe UI",system-ui,sans-serif}
h1{font-size:2rem;line-height:1.15;margin:0 0 8px}h2{font-size:1.2rem;margin:36px 0 6px}p{max-width:70ch}
#strip{display:flex;gap:3px;margin:16px 0 4px}#strip button{min-width:0;padding:8px 2px;border:1px solid var(--water);background:none;color:var(--ink);font:inherit;font-size:.75rem;cursor:pointer}
#strip button.on{background:var(--water);color:var(--bg)}svg,img{width:100%;height:auto}text{fill:var(--mute);font-size:12px}
input{width:100%;accent-color:var(--warn)}b{color:var(--warn)}.mute{color:var(--mute);font-size:.9rem}
</style>
<h1>The window closes. What did the server get?</h1>
<p>One simulated water-level sensor, one gateway. The sensor never knows how long the window is. Drag to cut the transmission.</p>
<div id="strip"></div><input id="k" type="range" min="0" value="2" aria-label="Frames received before the window closed">
<p id="say" aria-live="polite"></p><svg id="chart" viewBox="0 0 860 300" role="img" aria-label="Water level and what each server holds"></svg>
<p class="mute">Grey: sensor readings. Blue line: our gateway (straight lines between received points are estimates). Orange dots: oldest-first (FIFO) with the same bytes. Dashed: 3.0 m warning level.</p>
<h2>A lost acknowledgement</h2><p id="ack"></p>
<h2>A full buffer</h2><p id="full"></p>
<h2>Time to first alert, 200 simulated seeds</h2><img alt="Time to alert against window capacity" src="data:image/png;base64,__PNG__">
<p class="mute">Medians cover only events reached, so read them with the reached share. Baselines use a server-side detector.</p>
<h2>Limits</h2><p>Simulation only, synthetic data, untuned thresholds. The link counts bytes, not LoRa airtime. A gateway restarted without its snapshot can wrongly report “complete”. Scheduling is a greedy heuristic.</p>
<script>
const D=__DATA__,$=i=>document.getElementById(i),k=$("k");
const X=t=>40+t/D.end*810,Y=v=>270-(v-1.8)/3*250,path=p=>p.map((q,i)=>(i?"L":"M")+X(q[0])+" "+Y(q[1])).join("");
const dots=(p,c,r)=>p.map(q=>`<circle cx="${X(q[0])}" cy="${Y(q[1])}" r="${r}" fill="var(${c})"/>`).join("");
k.max=D.frames.length;
D.frames.forEach((f,i)=>{const b=document.createElement("button");b.style.flex=f[1];b.textContent=f[0]+" "+f[1]+" B";b.onclick=()=>{k.value=i+1;draw()};$("strip").append(b)});
function draw(){const s=D.steps[k.value];
[...$("strip").children].forEach((b,i)=>b.className=i<k.value?"on":"");
$("say").innerHTML=`<b>${s.bytes} bytes received. Stage: ${s.stage.replace("_"," ").toLowerCase()}.</b> ${s.alert?"The server has the alert.":"No alert yet."} Missing: ${s.missing.join(", ")||"nothing from the sensor's compressed curve"}.`;
$("chart").innerHTML=`<path d="M40 ${Y(3)}H850" stroke="var(--warn)" stroke-dasharray="6 5"/><text x="4" y="${Y(3)+4}">3 m</text><text x="4" y="${Y(2)+4}">2 m</text><text x="4" y="${Y(4)+4}">4 m</text><text x="760" y="295">minutes: ${D.end}</text><path d="${path(D.raw)}" fill="none" stroke="var(--mute)" opacity=".5" stroke-width="2"/><path d="${path(s.curve)}" fill="none" stroke="var(--water)" stroke-width="3"/>${dots(s.curve,"--water",4)}${dots(s.fifo,"--warn",4)}`}
k.oninput=draw;draw();
const a=D.ack;$("ack").textContent=`The sensor sent ${a.first} frames and heard nothing back, so it sent ${a.again} again. The gateway suppressed ${a.duplicates} repeats; its curve was ${a.same?"unchanged":"changed"}; final stage: ${a.stage.toLowerCase()}.`;
const f=D.full;$("full").textContent=`With the event store shrunk to 14 readings the sensor degraded (${f.log.join(", then ")}) and told the gateway, which reports ${f.stage.replace("_"," ").toLowerCase()}, not complete: ${f.missing.join(", ")}.`;
</script></html>"""


def main():
    frames, steps = cuts()
    data = {"end": NOW // 60, "raw": [[r.t_s / 60, r.level_m] for r in DATA], "frames": frames,
            "steps": steps, "ack": lost_ack(), "full": full_buffer()}
    png = base64.b64encode(Path("results/phase4/main/time_to_alert.png").read_bytes()).decode()
    Path("demo/demo.html").write_text(PAGE.replace("__DATA__", json.dumps(data)).replace("__PNG__", png),
                                      encoding="utf-8")
    print("wrote demo/demo.html;", "stages:", [s["stage"] for s in steps], data["ack"], data["full"]["log"])


if __name__ == "__main__":
    main()
