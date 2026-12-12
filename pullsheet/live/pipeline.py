"""The loop: watch the pages, read what is new, match it, hand it to a person.

    Tavily Extract (each page, against a saved baseline)
      -> a link the baseline does not have is a new notice
    Tavily Extract (the notice, and its PDF product list when there is one)
    Claude (prose -> fields, and "does this reach Washington?")
    plain code (every code must be on the page, or it is dropped)
    Sift's parser and matcher, unchanged  -> PULL or HELD
    a named person signs

Nobody has to ask it anything, and no step here can clear a line.
"""

from __future__ import annotations

import csv
import json
import re
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from pullsheet import db
from pullsheet.live import config, feed, reader, sources, store, tavily_io
from pullsheet.matching.lot import normalize_lot
from pullsheet.matching.normalize import normalize
from pullsheet.matching.run import run_matcher
from pullsheet.recalls import corpus
from pullsheet.recalls.parse import parse_record

WATCH: dict[str, Any] = {"running": False, "busy": False, "last_tick_at": None,
                         "next_tick_at": None}
_wake = threading.Event()
_stop = threading.Event()
_tick_lock = threading.Lock()


def _event(step: str, tool: str, detail: str, ms: int | None) -> dict[str, Any]:
    return {"step": step, "tool": tool, "detail": detail, "ms": ms, "at": store.now()}


# 1. Watch

def check_sources(conn: sqlite3.Connection) -> list[int]:
    """Fetch every page and compare it with the baseline. Returns new notice ids."""
    new_ids: list[int] = []

    # All four pages in one Tavily Extract request (the endpoint takes up to 20).
    pages = tavily_io.extract_many([src["url"] for src in sources.SOURCES])
    for src in sources.SOURCES:
        page = pages[src["url"]]
        key, when = src["key"], store.now()
        try:
            if isinstance(page, Exception):
                raise page
            items = sources.list_items(key, page["content"])
            # The page's own fingerprint: when it last changed at all, whether or
            # not the change was a new notice link.
            seen = store.get_meta(conn, f"page:{key}") or {}
            if page.get("sha256") and seen.get("sha256") != page["sha256"]:
                store.set_meta(conn, f"page:{key}", {"sha256": page["sha256"],
                                                     "changed_at": when})
            state = conn.execute("SELECT baseline_set FROM live_source_state WHERE key = ?",
                                 (key,)).fetchone()
            first_time = not (state and state["baseline_set"])
            for item in items:
                known = conn.execute("SELECT forgotten FROM live_items WHERE url = ?",
                                     (item["url"],)).fetchone()
                if known and not known["forgotten"]:
                    continue
                if known:  # taken out of the baseline by a replay: it is news again
                    conn.execute("UPDATE live_items SET forgotten = 0, first_seen_at = ? "
                                 "WHERE url = ?", (when, item["url"]))
                else:
                    conn.execute("INSERT INTO live_items (url, source_key, title, "
                                 "first_seen_at, in_baseline) VALUES (?,?,?,?,?)",
                                 (item["url"], key, item["title"], when, int(first_time)))
                if first_time:
                    continue  # the first look at a page is the baseline, not news
                found = _event("Found on the watched page", "Tavily Extract",
                               f"A link the saved baseline did not have, on the "
                               f"{src['agency']} page", page.get("ms"))
                if conn.execute("SELECT 1 FROM live_notices WHERE url = ? AND superseded = 0",
                                (item["url"],)).fetchone():
                    continue
                cur = conn.execute(
                    "INSERT INTO live_notices (url, source_key, title, first_seen_at, stage, "
                    "timeline) VALUES (?,?,?,?, 'found', ?)",
                    (item["url"], key, item["title"], when, json.dumps([found])))
                new_ids.append(cur.lastrowid)
            conn.execute(
                "INSERT INTO live_source_state (key, last_checked_at, status, error, items_seen, "
                "baseline_set, from_cache) VALUES (?,?,?,?,?,1,?) ON CONFLICT (key) DO UPDATE SET "
                "last_checked_at = excluded.last_checked_at, status = excluded.status, "
                "error = excluded.error, items_seen = excluded.items_seen, baseline_set = 1, "
                "from_cache = excluded.from_cache",
                (key, when, "ok", page.get("error") if page.get("from_cache") else None,
                 len(items), int(bool(page.get("from_cache")))))
        except Exception as err:  # noqa: BLE001
            conn.execute(
                "INSERT INTO live_source_state (key, last_checked_at, status, error) "
                "VALUES (?,?, 'error', ?) ON CONFLICT (key) DO UPDATE SET last_checked_at = "
                "excluded.last_checked_at, status = 'error', error = excluded.error",
                (key, when, str(err)[:300]))
        conn.commit()
    return new_ids


# 2. Read, 3. Match

def _family(notice_url: str, source_key: str) -> str:
    return "fsis" if "fsis.usda.gov" in notice_url else sources.BY_KEY[source_key]["family"]


def _live_snapshot(conn: sqlite3.Connection, family: str) -> int:
    row = conn.execute("SELECT id FROM recall_snapshots WHERE source = ? AND provenance = 'live' "
                       "AND file_path = 'live web pages (Tavily)'", (family,)).fetchone()
    if row:
        return row["id"]
    cur = conn.execute(
        "INSERT INTO recall_snapshots (source, captured_at, record_count, provenance, file_path, "
        "fetch_status) VALUES (?,?,0,'live','live web pages (Tavily)','live')",
        (family, store.now()))
    return cur.lastrowid


def _record_id(fields: dict[str, Any], url: str) -> str:
    number = (fields.get("agency_recall_number") or {}).get("value", "").strip()
    return number or "WEB-" + url.rstrip("/").rsplit("/", 1)[-1][:60]


def store_recall(conn: sqlite3.Connection, notice: sqlite3.Row,
                 fields: dict[str, Any]) -> list[int]:
    """Write the notice into Sift's own recall table, one record per product, in
    the same shape the committed corpus uses. Sift's parser reads the codes."""
    family = _family(notice["url"], notice["source_key"])
    snapshot_id = _live_snapshot(conn, family)
    products = fields.get("products") or []
    base = _record_id(fields, notice["url"])
    classification = (fields.get("classification") or {}).get("value", "").strip() or None
    when = store.now()
    ids: list[int] = []
    for n, product in enumerate(products, 1):
        record_id = base if len(products) == 1 else f"{base} #{n}"
        description = " ".join(x for x in (product.get("brand"), product.get("description"),
                                           product.get("size")) if x).strip() or notice["title"]
        code_info = reader.code_info(product)
        parsed = parse_record(description, code_info)
        raw = {"seen_on": notice["source_key"], "notice_url": notice["url"],
               "read_by": config.READ_MODEL, "fetched_with": "Tavily Extract", "product": product}
        conn.execute(
            """INSERT INTO recall_records
               (source, source_record_id, snapshot_id, recalling_firm, product_description,
                normalized_description, code_info, parsed_codes, classification, class_rank,
                report_date, received_at, reason_for_recall, status, raw_json)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,'active',?)
               ON CONFLICT (source, source_record_id) DO UPDATE SET
                   snapshot_id = excluded.snapshot_id, recalling_firm = excluded.recalling_firm,
                   product_description = excluded.product_description,
                   normalized_description = excluded.normalized_description,
                   code_info = excluded.code_info, parsed_codes = excluded.parsed_codes,
                   classification = excluded.classification, class_rank = excluded.class_rank,
                   report_date = excluded.report_date,
                   reason_for_recall = excluded.reason_for_recall, raw_json = excluded.raw_json""",
            (family, record_id, snapshot_id, (fields.get("recalling_firm") or {}).get("value"),
             description, normalize(description), code_info, json.dumps(parsed), classification,
             corpus.class_rank(classification), fields.get("posted_date") or when[:10], when,
             (fields.get("hazard") or {}).get("value"), json.dumps(raw)))
        ids.append(conn.execute(
            "SELECT id FROM recall_records WHERE source = ? AND source_record_id = ?",
            (family, record_id)).fetchone()["id"])
    conn.execute("UPDATE recall_snapshots SET record_count = (SELECT COUNT(*) FROM recall_records "
                 "WHERE snapshot_id = ?), captured_at = ? WHERE id = ?",
                 (snapshot_id, when, snapshot_id))
    conn.commit()
    return ids


def rematch(conn: sqlite3.Connection, reason: str) -> int:
    run_id = db.open_run(conn, "rematch", f"{reason} @ {store.now()}")
    run_matcher(conn, run_id)
    db.finalize_run(conn, run_id, corpus.corpus_note(conn))
    return run_id


def process_notice(conn: sqlite3.Connection, notice_id: int, force: bool = False) -> None:
    notice = conn.execute("SELECT * FROM live_notices WHERE id = ?", (notice_id,)).fetchone()
    if notice is None:
        return
    src = sources.BY_KEY[notice["source_key"]]
    timeline: list[dict[str, Any]] = json.loads(notice["timeline"] or "[]")
    clock = time.monotonic()
    store.update_notice(conn, notice_id, stage="reading", error=None)
    try:
        # Fetch the notice itself, and its product list when it links one.
        page = tavily_io.extract(notice["url"])
        text = sources.main_text(page["content"])
        note = f"{len(text):,} characters of notice text"
        if page.get("from_cache"):
            note += " (saved copy: the live fetch failed)"
        timeline.append(_event("Fetch the notice", "Tavily Extract", note, page["ms"]))
        for pdf in sources.pdf_links(page["content"], notice["url"])[:1]:
            try:
                extra = tavily_io.extract(pdf)
                text += f"\n\n--- Attached product list: {pdf} ---\n{extra['content']}"
                timeline.append(_event("Fetch the product list (PDF)", "Tavily Extract",
                                       f"{len(extra['content']):,} characters", extra["ms"]))
            except Exception as err:  # noqa: BLE001
                timeline.append(_event("Fetch the product list (PDF)", "Tavily Extract",
                                       f"Could not be read: {str(err)[:80]}", None))
        store.update_notice(conn, notice_id, source_text=text, fetched_at=page["fetched_at"],
                            timeline=timeline)

        # Claude reads. Code then checks every code against the page.
        fields, reasoning, meta = reader.read_notice(
            text, notice["url"], f"{src['agency']}: {src['name']}")
        dropped = reader.verify_codes(fields, text)
        products = fields.get("products") or []
        codes = sum(len(p["upcs"]) + len(p["lot_codes"]) + len(p["item_codes"]) for p in products)
        detail = f"{len(products)} product(s), {codes} code(s) checked against the page"
        if dropped:
            detail += f"; {len(dropped)} dropped as not on the page"
        timeline.append(_event("Read the notice into fields", f"Claude ({meta['model']})",
                               detail, meta["ms"]))
        store.update_notice(conn, notice_id, stage="read", fields=fields, reasoning=reasoning,
                            timeline=timeline)

        firm = (fields.get("recalling_firm") or {}).get("value", "").strip()
        family = _family(notice["url"], notice["source_key"])

        # Is it in the data feed? (measured, for the comparison on screen)
        started = time.monotonic()
        feed_check = feed.check(firm, family)
        timeline.append(_event("Look for it in the data feed", "openFDA", feed_check["note"],
                               int((time.monotonic() - started) * 1000)))
        store.update_notice(conn, notice_id, feed_check=feed_check, timeline=timeline)

        reach = (fields.get("reach") or {}).get("decision", "unclear")
        if not fields.get("is_food_recall") or not products:
            timeline.append(_event("Decide whether to match", "Sift",
                                   "Not a food recall with named products. Kept on record, "
                                   "not matched.", 0))
            stage, recall_ids, run_id = "not_applicable", [], None
        elif reach == "no" and not force:
            timeline.append(_event("Decide whether to match", "Sift",
                                   "The notice lists where it was sold and Washington is not "
                                   "there. Kept on record. A person can match it anyway.", 0))
            stage, recall_ids, run_id = "not_applicable", [], None
        else:
            started = time.monotonic()
            recall_ids = store_recall(conn, notice, fields)
            run_id = rematch(conn, f"live notice {notice_id}")
            lines = notice_lines(conn, recall_ids)
            pulls = sum(1 for line in lines if line["status"] == "PULL")
            timeline.append(_event(
                "Match against the kitchen's records", "Sift matcher (plain code)",
                f"{pulls} to pull, {len(lines) - pulls} held for a person",
                int((time.monotonic() - started) * 1000)))
            stage = "matched"
        elapsed = round(time.monotonic() - clock, 1)
        store.update_notice(conn, notice_id, stage=stage, recall_ids=recall_ids, run_id=run_id,
                            timeline=timeline, elapsed_seconds=elapsed)

        # The firm's other brand names: what else to look for on the shelf.
        if config.ENTITY_LOOKUP and firm and stage == "matched":
            try:
                started = time.monotonic()
                results = tavily_io.search(f"{firm} food brands product names", max_results=5)
                data, _meta = reader.brands_for_firm(firm, results)
                entity = {"firm": firm, "summary": data.get("summary"),
                          "brands": data.get("brands") or []}
                timeline.append(_event("Look up the firm's brand names", "Tavily Search + Claude",
                                       f"{len(entity['brands'])} brand name(s), each with its source",
                                       int((time.monotonic() - started) * 1000)))
                store.update_notice(conn, notice_id, entity=entity, timeline=timeline)
            except Exception as err:  # noqa: BLE001
                timeline.append(_event("Look up the firm's brand names", "Tavily Search + Claude",
                                       f"Skipped: {str(err)[:80]}", None))
                store.update_notice(conn, notice_id, timeline=timeline)
    except Exception as err:  # noqa: BLE001
        timeline.append(_event("Stopped", "Sift", str(err)[:200], None))
        store.update_notice(conn, notice_id, stage="error", error=str(err)[:300],
                            timeline=timeline)


# The loop

def tick() -> None:
    if not _tick_lock.acquire(blocking=False):
        return
    WATCH["busy"] = True
    conn = store.connect()
    try:
        if store.get_meta(conn, "feed") is None:
            try:
                store.set_meta(conn, "feed", feed.measure())
            except Exception:  # noqa: BLE001
                pass
        check_sources(conn)
        WATCH["last_tick_at"] = store.now()
        # Closest to the kitchen first: county, then state, then federal.
        waiting = conn.execute(
            "SELECT id FROM live_notices WHERE stage = 'found' AND superseded = 0 ORDER BY "
            "CASE source_key WHEN 'king_county' THEN 0 WHEN 'wa_doh' THEN 1 ELSE 2 END, id "
            "LIMIT ?", (config.MAX_NEW_PER_TICK,)).fetchall()
        for row in waiting:
            process_notice(conn, row["id"])
    finally:
        conn.close()
        WATCH["busy"] = False
        WATCH["last_tick_at"] = store.now()
        _tick_lock.release()


def _loop() -> None:
    WATCH["running"] = True
    while not _stop.is_set():
        try:
            tick()
        except Exception as err:  # noqa: BLE001
            print(f"[live] check failed: {err}")
        WATCH["next_tick_at"] = (datetime.now(timezone.utc)
                                 + timedelta(seconds=config.INTERVAL)).isoformat(timespec="seconds")
        _wake.wait(config.INTERVAL)
        _wake.clear()
    WATCH["running"] = False


def start() -> threading.Thread:
    thread = threading.Thread(target=_loop, daemon=True, name="live-watch")
    thread.start()
    return thread


def wake() -> None:
    _wake.set()


def forget(conn: sqlite3.Connection, notice_id: int | None = None,
           url_contains: str | None = None) -> int | None:
    """Take a notice back out of the baseline, so the next check finds it again.
    This is the demo control. Nothing is removed: the link is marked forgotten
    and the earlier reading is kept, marked superseded."""
    if url_contains:
        like = f"%{url_contains}%"
        conn.execute("UPDATE live_notices SET superseded = 1 WHERE url LIKE ?", (like,))
        cur = conn.execute("UPDATE live_items SET forgotten = 1 WHERE url LIKE ?", (like,))
        conn.commit()
        return cur.rowcount
    row = (conn.execute("SELECT id, url FROM live_notices WHERE id = ? AND superseded = 0",
                        (notice_id,)).fetchone()
           if notice_id else
           conn.execute("SELECT id, url FROM live_notices WHERE superseded = 0 "
                        "ORDER BY id DESC LIMIT 1").fetchone())
    if row is None:
        return None
    conn.execute("UPDATE live_notices SET superseded = 1 WHERE id = ?", (row["id"],))
    conn.execute("UPDATE live_items SET forgotten = 1 WHERE url = ?", (row["url"],))
    conn.commit()
    return row["id"]


# What the screen reads

def notice_lines(conn: sqlite3.Connection, recall_ids: list[int]) -> list[dict[str, Any]]:
    run = db.latest_ok_run(conn)
    if not recall_ids or run is None:
        return []
    marks = ",".join("?" * len(recall_ids))
    rows = conn.execute(f"""
        SELECT m.id AS match_id, m.status, m.tier, m.evidence_kind, m.trigger_inventory_text,
               m.trigger_recall_text, m.lot_note, m.inventory_record_id, i.storage_location,
               i.raw_description AS description, i.quantity, i.unit, i.pack_size, i.lot_code,
               i.brand, i.identity_key, r.product_description AS recall_product, r.source,
               r.source_record_id, r.parsed_codes
          FROM matches m
          JOIN inventory_records i ON i.id = m.inventory_record_id
          JOIN recall_records r ON r.id = m.recall_record_id
         WHERE m.run_id = ? AND m.recall_record_id IN ({marks})
         ORDER BY CASE m.status WHEN 'PULL' THEN 0 ELSE 1 END,
                  CASE m.tier WHEN 'CONFIRMED' THEN 0 WHEN 'PROBABLE' THEN 1 ELSE 2 END,
                  i.storage_location, m.id""",
        (run["id"], *recall_ids)).fetchall()
    out = []
    for row in rows:
        line = dict(row)
        _lot_check(line, json.loads(line.pop("parsed_codes") or "{}"))
        key = db.subject_key(line.pop("identity_key"), line.pop("source"),
                             line.pop("source_record_id"))
        decision = conn.execute("SELECT kind, actor, created_at FROM decisions WHERE "
                                "subject_key = ? ORDER BY id DESC LIMIT 1", (key,)).fetchone()
        line.update(cleared=bool(decision and decision["kind"] == "clear_match"),
                    confirmed=bool(decision and decision["kind"] == "confirm_pulled"),
                    decided_by=decision["actor"] if decision else None,
                    decided_at=decision["created_at"] if decision else None)
        out.append(line)
    return _one_per_shelf_item(out)


def _lot_check(line: dict[str, Any], parsed: dict[str, Any]) -> None:
    """Say in words whether the lot on the kitchen's record is one the notice
    lists. Words only: the matcher's PULL or HELD is not touched, so a barcode
    match with a different lot stays on the sheet until a person decides."""
    listed = {normalize_lot(lot) for lot in parsed.get("lots") or []} - {None, ""}
    mine = normalize_lot(line.get("lot_code"))
    if not listed or not mine:
        return
    count = f"{len(listed)} lot code{'s' if len(listed) != 1 else ''}"
    if mine in listed:
        note = f"lot {line['lot_code']} is one of the {count} this notice lists for the product"
    else:
        note = (f"lot {line['lot_code']} is not among the {count} this notice lists for the "
                f"product. The barcode matches, so it stays here until a person decides")
    line["lot_note"] = "; ".join(x for x in (line.get("lot_note"), note) if x)


def _one_per_shelf_item(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One line per thing on the shelf. A notice that lists twenty pack sizes can
    match one case twenty ways; the strongest match is shown and the rest ride
    with it, so a signature covers all of them and none is hidden."""
    grouped: dict[int, dict[str, Any]] = {}
    for line in lines:  # already ordered strongest first
        item = line.pop("inventory_record_id")
        head = grouped.get(item)
        if head is None:
            line["match_ids"] = [line["match_id"]]
            line["also_count"] = 0
            grouped[item] = line
        else:
            head["match_ids"].append(line["match_id"])
            head["also_count"] += 1
            head["cleared"] = head["cleared"] and line["cleared"]
            head["confirmed"] = head["confirmed"] and line["confirmed"]
    return list(grouped.values())


def sign_line(conn: sqlite3.Connection, match_id: int) -> list[int]:
    """Every match the line with this match stands for: the same shelf item
    against the same notice, in the same run."""
    row = conn.execute("SELECT run_id, inventory_record_id, recall_record_id FROM matches "
                       "WHERE id = ?", (match_id,)).fetchone()
    if row is None:
        return []
    for notice in conn.execute("SELECT recall_ids FROM live_notices WHERE superseded = 0"):
        recall_ids = json.loads(notice["recall_ids"] or "[]")
        if row["recall_record_id"] in recall_ids:
            marks = ",".join("?" * len(recall_ids))
            return [r["id"] for r in conn.execute(
                f"SELECT id FROM matches WHERE run_id = ? AND inventory_record_id = ? "
                f"AND recall_record_id IN ({marks}) ORDER BY id",
                (row["run_id"], row["inventory_record_id"], *recall_ids))]
    return [match_id]


def _summary(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    fields = json.loads(row["fields"]) if row["fields"] else None
    lines = (notice_lines(conn, json.loads(row["recall_ids"] or "[]"))
             if row["stage"] == "matched" else [])
    reach = (fields or {}).get("reach", {}).get("decision")
    return {"id": row["id"], "source_key": row["source_key"],
            "source_name": sources.BY_KEY[row["source_key"]]["agency"],
            "title": row["title"], "url": row["url"], "first_seen_at": row["first_seen_at"],
            "stage": row["stage"],
            "reaches_washington": None if reach is None else reach != "no",
            "pull_count": sum(1 for line in lines if line["status"] == "PULL"),
            "held_count": sum(1 for line in lines if line["status"] == "HELD"),
            "elapsed_seconds": row["elapsed_seconds"], "error": row["error"]}


def state(conn: sqlite3.Connection) -> dict[str, Any]:
    feed_stats = store.get_meta(conn, "feed")
    states = {r["key"]: r for r in conn.execute("SELECT * FROM live_source_state")}
    source_rows = []
    for src in sources.SOURCES:
        st = states.get(src["key"])
        note = src["feed_note"]
        if src["has_feed"] and feed_stats and feed_stats.get("median_days") is not None:
            note = f"Data feed: median {feed_stats['median_days']} days late"
        source_rows.append({
            "key": src["key"], "agency": src["agency"], "name": src["name"], "url": src["url"],
            "scope": src["scope"], "has_feed": src["has_feed"], "feed_note": note,
            "last_checked_at": st["last_checked_at"] if st else None,
            "status": st["status"] if st else "never", "error": st["error"] if st else None,
            "items_seen": st["items_seen"] if st else 0,
            "from_cache": bool(st["from_cache"]) if st else False,
            "page_changed_at": (store.get_meta(conn, f"page:{src['key']}") or {}).get("changed_at"),
            "new_count": conn.execute("SELECT COUNT(*) FROM live_notices WHERE source_key = ? "
                                      "AND superseded = 0", (src["key"],)).fetchone()[0]})
    lines = conn.execute("SELECT COUNT(*) FROM inventory_records WHERE superseded_by IS NULL"
                         ).fetchone()[0]
    notices = [_summary(conn, r) for r in conn.execute(
        "SELECT * FROM live_notices WHERE superseded = 0 ORDER BY id DESC LIMIT 40")]
    return {
        "generated_at": store.now(),
        "kitchen": {"name": config.KITCHEN_NAME, "note": config.KITCHEN_NOTE,
                    "is_sample": True, "line_count": lines},
        "watch": {**WATCH, "interval_seconds": config.INTERVAL, "model": config.READ_MODEL,
                  "tavily_calls": sum(tavily_io.CALLS.values()),
                  "claude_calls": reader.CALLS["count"], "tavily_mode": tavily_io.mode(),
                  "tavily_via": dict(tavily_io.VIA)},
        "sources": source_rows, "feed": feed_stats, "notices": notices,
    }


def notice_detail(conn: sqlite3.Connection, notice_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM live_notices WHERE id = ?", (notice_id,)).fetchone()
    if row is None:
        return None
    fields = json.loads(row["fields"]) if row["fields"] else None
    recall_ids = json.loads(row["recall_ids"] or "[]")
    out = _summary(conn, row)
    out.update({
        "source_text": row["source_text"], "fetched_at": row["fetched_at"], "fields": fields,
        "reach": (fields or {}).get("reach"), "reasoning": row["reasoning"],
        "entity": json.loads(row["entity"]) if row["entity"] else None,
        "timeline": json.loads(row["timeline"] or "[]"),
        "feed_check": json.loads(row["feed_check"]) if row["feed_check"] else None,
        "lines": notice_lines(conn, recall_ids) if row["stage"] == "matched" else [],
        "run_id": row["run_id"],
    })
    return out


# The kitchen's own records, from a photo

HEADERS = ["Storage Location", "Item Description", "Qty On Hand", "UOM", "Pack Size", "Case UPC",
           "Lot #", "Brand", "Manufacturer", "Mfr Item #", "Vendor", "Vendor Item #", "Unit Cost",
           "Received Date"]


def add_kitchen_rows(conn: sqlite3.Connection, rows: list[dict[str, Any]],
                     uploads: Path) -> dict[str, Any]:
    """Rows a person has looked over go in through Sift's ordinary spreadsheet
    path, so they are merged, matched and audited like any other delivery."""
    from pullsheet.adapters.spreadsheet_upload import SpreadsheetUploadAdapter

    uploads.mkdir(parents=True, exist_ok=True)
    path = uploads / f"kitchen-photo-{datetime.now().strftime('%Y%m%d-%H%M%S')}.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(HEADERS)
        for row in rows:
            description = str(row.get("description") or "").strip()
            if not description:
                continue
            writer.writerow([
                str(row.get("storage_location") or "Not yet shelved (from photo)").strip(),
                description, str(row.get("quantity") or "").strip() or "1",
                str(row.get("unit") or "CS").strip(), str(row.get("pack_size") or "").strip(),
                re.sub(r"\D", "", str(row.get("upc") or "")),
                str(row.get("lot_code") or "").strip(), str(row.get("brand") or "").strip(),
                str(row.get("manufacturer") or "").strip(), "", "", "", "",
                datetime.now().date().isoformat()])
    adapter = SpreadsheetUploadAdapter()
    _headers, mapping, _ambiguous = adapter.inspect(path)
    result = db.ingest_file(conn, path, adapter, mapping)
    return {"status": result.get("status"), "run_id": result.get("run_id"),
            "added": result.get("records_written", 0), "reason": result.get("reason")}
