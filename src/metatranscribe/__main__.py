"""Allow running via `python -m metatranscribe`."""

from __future__ import annotations

import sys

from metatranscribe.cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
