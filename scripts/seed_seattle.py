"""Set up the Seattle demo from nothing.

    python scripts/seed_seattle.py                # default demo notice
    python scripts/seed_seattle.py kayem-foods    # choose which notice(s) to replay

What it does, in order:
  1. rebuilds the database and loads the September 2026 data-feed snapshot
     (the corpus Sift read before the Build Day);
  2. loads the sample kitchen records in data/seattle/;
  3. takes a baseline of the four live agency pages through Tavily;
  4. forgets the named notice(s), so that when the app starts, the watcher
     finds them as new and runs the whole chain on its own.

Step 4 is the only staging in the demo, and the screen says so: the recalls,
the pages and every fetch are real.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pullsheet import db  # noqa: E402
from pullsheet.adapters.sftp_drop import SftpDropAdapter  # noqa: E402
from pullsheet.live import pipeline, store  # noqa: E402
from pullsheet.recalls.corpus import load_snapshots  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
KITCHEN = ROOT / "data" / "seattle" / "inventory_sample_kitchen.csv"
DEFAULT_REPLAY = ["kind-voluntarily", "post-consumer-brands"]


def main(patterns: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    db.reset()
    store._ready.clear()
    conn = db.connect(db.DB_PATH)
    counts = load_snapshots(conn)
    db.load_menu_fixtures(conn)
    print(f"data-feed snapshot loaded: {sum(counts.values())} recall records")
    result = db.ingest_file(conn, KITCHEN, SftpDropAdapter())
    if result["status"] != "ok":
        print("kitchen records were refused:", result.get("reason"))
        return 1
    print(f"sample kitchen loaded: {result['records_written']} lines "
          f"({result['matches']['PULL']} already match the September snapshot)")
    conn.close()

    conn = store.connect()
    pipeline.check_sources(conn)
    for row in conn.execute("SELECT key, status, error, items_seen FROM live_source_state"):
        print(f"baseline {row['key']}: {row['status']}, {row['items_seen']} notices"
              + (f" ({row['error']})" if row["error"] else ""))
    for pattern in patterns:
        print(f"forgot '{pattern}': {pipeline.forget(conn, url_contains=pattern)} link(s)")
    conn.close()
    print("\nReady. Start the app:  python -m pullsheet.main   then open "
          "http://127.0.0.1:8000/live")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:] or DEFAULT_REPLAY))
