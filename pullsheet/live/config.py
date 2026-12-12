"""Settings for the live watch. Keys come from the environment; ``.env`` is
loaded when present. Nothing in this file is a secret."""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent

try:  # .env is optional
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
except Exception:  # noqa: BLE001
    pass

LIVE_DIR = ROOT / "data" / "live"
CACHE_DIR = LIVE_DIR / "cache"

# Claude. The reading step is the one place judgment is needed, so it gets the
# newest model. Effort is the speed dial: "low" keeps notice-to-sheet short.
READ_MODEL = os.getenv("SIFT_READ_MODEL", "claude-fable-5-2")
READ_EFFORT = os.getenv("SIFT_READ_EFFORT", "low")
SMALL_MODEL = os.getenv("SIFT_SMALL_MODEL", "claude-haiku-5-5")

# How often the watcher checks every page, in seconds.
INTERVAL = int(os.getenv("SIFT_WATCH_INTERVAL", "120"))
# How many newly found notices one check will read. The rest wait for the next.
MAX_NEW_PER_TICK = int(os.getenv("SIFT_MAX_NEW_PER_TICK", "2"))
ENTITY_LOOKUP = os.getenv("SIFT_ENTITY_LOOKUP", "1") != "0"

KITCHEN_NAME = os.getenv("SIFT_KITCHEN_NAME", "Sample school kitchen, Seattle")
KITCHEN_NOTE = os.getenv(
    "SIFT_KITCHEN_NOTE",
    "Sample records shaped like a school kitchen's orders. Not a real school's "
    "inventory, and Seattle Public Schools is not a partner.",
)
