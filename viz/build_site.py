"""Builds site/, a static copy of the live dashboard for GitHub Pages or Cloudflare Pages.
    python -m viz.build_site
The simulator runs in the visitor's browser (Pyodide), so no server is needed."""
import zipfile
from pathlib import Path

from viz.record import SCENARIOS, page, record

ROOT = Path(__file__).resolve().parent.parent
PACKAGES = ["sensor", "server", "simulator", "evaluation", "viz", "security", "dashboard"]


def main():
    site = ROOT / "site"
    site.mkdir(exist_ok=True)
    (site / "animation.html").write_text(page({n: record(n) for n in SCENARIOS}, "browser"), encoding="utf-8")
    files = list(ROOT.glob("*.py")) + [f for p in PACKAGES for f in (ROOT / p).glob("*.py")]
    with zipfile.ZipFile(site / "sim.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            z.write(f, f.relative_to(ROOT).as_posix())
    (site / "security.html").write_text((ROOT / "viz" / "security.html").read_text(encoding="utf-8"), encoding="utf-8")
    print("wrote site/animation.html, security.html and sim.zip")


if __name__ == "__main__":
    main()
