"""Builds site/, a static copy of the live dashboard for GitHub Pages or Cloudflare Pages.
    python -m viz.build_site
The simulator runs in the visitor's browser (Pyodide), so no server is needed."""
import zipfile
from pathlib import Path

from viz.record import SCENARIOS, page, record

ROOT = Path(__file__).resolve().parent.parent
PACKAGES = ["sensor", "server", "simulator", "phase6", "viz"]


def main():
    site = ROOT / "site"
    site.mkdir(exist_ok=True)
    (site / "index.html").write_text(page({n: record(n) for n in SCENARIOS}, "browser"), encoding="utf-8")
    files = list(ROOT.glob("*.py")) + [f for p in PACKAGES for f in (ROOT / p).glob("*.py")]
    with zipfile.ZipFile(site / "sim.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            z.write(f, f.relative_to(ROOT).as_posix())
    print("wrote site/index.html and site/sim.zip")


if __name__ == "__main__":
    main()
