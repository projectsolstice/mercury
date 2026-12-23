"""Module runner for `python3 -B -m tools.solstice_build`."""

from __future__ import annotations

import sys

from tools.solstice_build.cli import main

if __name__ == "__main__":
    sys.exit(main())
