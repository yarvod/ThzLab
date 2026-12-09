"""thzlab-bot.exe: the Telegram bot of a build, a console program the window starts as
its child (entry point for PyInstaller; thzlab-bot from PyPI is the same program)."""

import sys

from thzlab_bot.app import main

if __name__ == "__main__":
    sys.exit(main())
