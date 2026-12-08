"""Fetch the viewer's web assets into thzlab_gui/web/vendor/ (never committed).

    uv run python scripts/fetch_web_assets.py

The viewer draws ```mermaid blocks with mermaid.js; without it a diagram is shown
as its code. build.sh, build.bat and the release workflow run this; a file of the
pinned version already in place is kept. A version on npm never changes, so the
pin names exactly what is fetched.
"""

import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENDOR = ROOT / "packages/thzlab-gui/src/thzlab_gui/web/vendor"
MERMAID_VERSION = "11.4.1"
ASSETS = {
    "mermaid.min.js": f"https://cdn.jsdelivr.net/npm/mermaid@{MERMAID_VERSION}/dist/mermaid.min.js",
}
# Which version the files in VENDOR are: a new pin fetches them again
STAMP = VENDOR / "VERSION"


def main() -> int:
    if STAMP.is_file() and STAMP.read_text("utf-8").strip() == MERMAID_VERSION:
        print(f"mermaid {MERMAID_VERSION} is in {VENDOR}")
        return 0
    VENDOR.mkdir(parents=True, exist_ok=True)
    for name, url in ASSETS.items():
        with urllib.request.urlopen(url, timeout=60) as response:
            data = response.read()
        (VENDOR / name).write_bytes(data)
        print(f"{name}: {len(data) // 1024} KiB from {url}")
    STAMP.write_text(MERMAID_VERSION + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
