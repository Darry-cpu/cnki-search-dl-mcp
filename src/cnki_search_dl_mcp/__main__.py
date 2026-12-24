"""Allow running via `python -m cnki_search_dl_mcp`."""
from __future__ import annotations

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
