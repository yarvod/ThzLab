"""`python -m thzlab_bot`: how the window starts the bot from sources and installed
packages (a build starts its thzlab-bot program)."""

import sys

from thzlab_bot.app import main

sys.exit(main())
