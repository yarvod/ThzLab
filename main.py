"""ThzLab: the window (entry point for `uv run python main.py` and PyInstaller)."""

import sys


def main() -> int:
    from thzlab_gui.app import main as gui

    return gui(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
