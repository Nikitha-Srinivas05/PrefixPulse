"""Builds viz/security.html: attacks, restarts, security cost and many sensors, from real runs.
    python -m simulator.compare_security     # writes results/security/cost.csv
    python -m simulator.multi                # writes results/security/multi.csv
    python -m viz.security_report"""
import csv
from html import escape
from pathlib import Path

from simulator.attack_run import run

ROOT = Path(__file__).resolve().parent.parent
CSS = """:root{color-scheme:light dark}body{font:15px/1.5 system-ui,sans-serif;max-width:960px;
margin:24px auto;padding:0 16px}table{border-collapse:collapse;width:100%;margin:8px 0 24px}
th,td{border-bottom:1px solid #8884;padding:6px 8px;text-align:right}th:first-child,
td:first-child{text-align:left}.wrap{overflow-x:auto}.card{display:inline-block;border:1px solid #8886;
border-radius:8px;padding:8px 16px;margin:0 8px 8px 0}.card b{display:block;font-size:24px}"""


def table(head, rows):
    cell = lambda tag, row: "".join(f"<{tag}>{escape(str(v))}</{tag}>" for v in row)
    return (f"<div class=wrap><table><tr>{cell('th', head)}</tr>"
            + "".join(f"<tr>{cell('td', r)}</tr>" for r in rows) + "</table></div>")


def from_csv(name):
    path = ROOT / "results" / "security" / name
    if not path.exists():
        return f"<p>No data yet: {escape(name)} has not been generated.</p>"
    with open(path, newline="") as f:
        rows = list(csv.reader(f))
    return table([h.replace("_", " ") for h in rows[0]], rows[1:])


def main():
    clean, hostile = run(False), run(True)
    same = clean["final"] == hostile["final"]
    total, stopped = sum(hostile["tried"].values()), sum(hostile["blocked"].values())
    restarts = sum("both restarted" in r["notes"] for r in hostile["log"])
    cards = [("hostile inputs blocked", f"{stopped} / {total}"), ("restarts", restarts),
             ("data same as clean run", "yes" if same else "NO")]
    parts = ["<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>",
             f"<title>PrefixPulse security and recovery</title><style>{CSS}</style>",
             "<h1>PrefixPulse: security and recovery</h1><p>Simulated radio link. "
             "Every number comes from running the code.</p>",
             "".join(f"<span class=card>{escape(k)}<b>{escape(str(v))}</b></span>" for k, v in cards),
             "<h2>Attacks</h2>",
             table(["attack", "tried", "blocked"],
                   [(k, v, hostile["blocked"][k]) for k, v in hostile["tried"].items()]),
             "<h2>Timeline of the attacked run</h2>",
             table(["hour", "frames queued", "frames arrived", "curve points at gateway",
                    "events known", "what happened"],
                   [(r["hour"], r["sent"], r["arrived"], r["points"], r["events"],
                     ", ".join(r["notes"])) for r in hostile["log"]]),
             "<h2>What security costs</h2><p>200 runs. Budget = mean window size in bytes.</p>",
             from_csv("cost.csv"),
             "<h2>Several sensors sharing one window</h2><p>50 runs. Turn requests are a modelled "
             "byte cost, not a built protocol. Fairness: 1.0 means equal data from every sensor.</p>",
             from_csv("multi.csv")]
    (ROOT / "viz" / "security.html").write_text("".join(parts), encoding="utf-8")
    print("wrote viz/security.html")


if __name__ == "__main__":
    main()
