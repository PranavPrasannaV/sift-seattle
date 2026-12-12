"""End-to-end check of the live watch against the real pages.

    python scripts/live_smoke.py post-consumer-brands kayem-foods

Takes a baseline of all four pages, forgets the named notices, checks again so
the watcher finds them as new, then reads and matches each one. Prints what
Claude read and what the matcher decided. Costs a few Tavily and Claude calls.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pullsheet.live import pipeline, store  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")


def main(patterns: list[str]) -> int:
    conn = store.connect()
    pipeline.check_sources(conn)
    for row in conn.execute("SELECT key, status, error, items_seen FROM live_source_state"):
        print(f"source {row['key']}: {row['status']}, {row['items_seen']} notices listed"
              + (f" ({row['error']})" if row["error"] else ""))
    for pattern in patterns:
        print(f"forget '{pattern}':", pipeline.forget(conn, url_contains=pattern), "link(s)")
    new_ids = pipeline.check_sources(conn)
    print("found as new:", new_ids)
    for notice_id in new_ids:
        pipeline.process_notice(conn, notice_id)
        detail = pipeline.notice_detail(conn, notice_id)
        print("\n=====", detail["title"])
        print("stage:", detail["stage"], "| elapsed:", detail["elapsed_seconds"], "s",
              "| error:", detail["error"])
        fields = detail["fields"] or {}
        for name in ("recalling_firm", "agency_recall_number", "hazard", "classification",
                     "distribution"):
            print(f"  {name}: {(fields.get(name) or {}).get('value')!r}")
        print("  posted:", fields.get("posted_date"), "| reach:", json.dumps(detail["reach"]))
        print("  establishments:", fields.get("establishment_numbers"))
        for product in (fields.get("products") or [])[:12]:
            print("  -", product["brand"], "|", product["description"], "|", product["size"])
            print("      upcs", product["upcs"][:6], "lots", product["lot_codes"][:6],
                  "dates", product["date_codes"][:4], "items", product["item_codes"][:4])
        print("  products total:", len(fields.get("products") or []),
              "| dropped:", fields.get("dropped_codes"))
        print("  feed:", detail["feed_check"])
        print("  entity:", json.dumps(detail["entity"])[:400])
        for event in detail["timeline"]:
            print(f"  [{event['ms']} ms] {event['step']} <{event['tool']}> {event['detail']}")
        for line in detail["lines"]:
            print("  LINE", line["status"], line["tier"], line["evidence_kind"], "|",
                  line["description"], "| lot", line["lot_code"], "|", line["storage_location"],
                  "|", line["trigger_inventory_text"], "~", line["trigger_recall_text"],
                  "|", line["lot_note"])
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:] or ["post-consumer-brands"]))
