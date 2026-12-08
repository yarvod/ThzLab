"""thzlab-cli.exe: the command line of a build, a console program next to the
windowed ThzLab.exe (entry point for PyInstaller; thzlab from PyPI is the same
command)."""

import sys

from thzlab_cli.app import main

if __name__ == "__main__":
    sys.exit(main())
