"""Start ThzLab's window on a journal of one entry and ask its viewer, over
Chromium's debugging port, whether it drew the entry: its table and its Mermaid
diagram. The release checks with it that QtWebEngine works in the trimmed build.

    uv run python check_viewer.py                # the window from sources
    uv run python check_viewer.py dist/ThzLab    # a build's ThzLab and thzlab-cli

It needs a display: offscreen, QtWebEngine loads no page. The journal and the
program's settings live in a temporary folder.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import websocket

ROOT = Path(__file__).resolve().parent
PORT = 9333
WAIT_S = 90
PROBE = (
    "JSON.stringify({tables: document.querySelectorAll('table').length,"
    " diagrams: document.querySelectorAll('.mermaid svg').length})"
)


def programs(build: Path | None) -> tuple[str, str]:
    """The window and the command line: of a build, or of this environment."""
    if build is None:
        return shutil.which("thzlab-gui"), shutil.which("thzlab")
    exe = ".exe" if sys.platform == "win32" else ""
    return str(build / f"ThzLab{exe}"), str(build / f"thzlab-cli{exe}")


def page_state() -> dict | None:
    """What the viewer's page shows, or None while no page is there yet."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=2) as r:
            pages = json.load(r)
    except OSError:
        return None
    for page in pages:
        if page.get("type") == "page" and page["url"].startswith("file:"):
            return evaluate(page["webSocketDebuggerUrl"])
    return None


def evaluate(address: str) -> dict | None:
    """The probe's answer from the page, or None while it is still loading."""
    call = {"id": 1, "method": "Runtime.evaluate", "params": {"expression": PROBE}}
    try:
        socket = websocket.create_connection(address, timeout=5)
        try:
            socket.send(json.dumps(call))
            answer = json.loads(socket.recv())
        finally:
            socket.close()
    except (OSError, websocket.WebSocketException):
        return None
    return json.loads(answer["result"]["result"]["value"])


def drawn(state: dict | None) -> bool:
    return bool(state and state["tables"] and state["diagrams"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("build", nargs="?", type=Path, help="a build's folder")
    window, cli = programs(parser.parse_args().build)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        env = dict(
            os.environ,
            HOME=folder,
            APPDATA=folder,
            XDG_CONFIG_HOME=folder,
            THZLAB_CONFIG_DIR=folder,
        )
        journal = Path(folder) / "journal"
        page = ROOT / "assets" / "thzlab.png"
        subprocess.run([cli, "init", str(journal)], env=env, check=True)
        subprocess.run(
            [
                cli,
                "--simulate",
                "--journal",
                str(journal),
                "add",
                str(page),
                "--digitize",
            ],
            env=env,
            check=True,
        )
        env["QTWEBENGINE_REMOTE_DEBUGGING"] = str(PORT)
        app = subprocess.Popen(
            [window, "--journal", str(journal), "--quit-after", str(WAIT_S + 30)],
            env=env,
        )
        state = None
        deadline = time.monotonic() + WAIT_S
        try:
            while not drawn(state) and time.monotonic() < deadline:
                if app.poll() is not None:
                    print(f"the window quit with {app.returncode}")
                    return 1
                state = page_state()
                time.sleep(0.5)
        finally:
            app.terminate()
            app.wait(timeout=30)
    print(f"viewer: {state}")
    if not drawn(state):
        print("the viewer drew no table and diagram of the entry")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
