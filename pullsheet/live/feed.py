"""The comparison: what the public data feed knows, and how late it is.

openFDA's food enforcement feed is what Sift read before today, and what most
recall tools read. These functions measure it; nothing here is assumed.
"""

from __future__ import annotations

import re
import statistics
from datetime import date, datetime, timedelta, timezone
from typing import Any

import httpx

API = "https://api.fda.gov/food/enforcement.json"


def _d(value: str | None) -> date | None:
    try:
        return datetime.strptime(value or "", "%Y%m%d").date()
    except ValueError:
        return None


def measure(sample: int = 100) -> dict[str, Any]:
    """Days from a recall starting to it appearing in the feed, on the newest records."""
    doc = httpx.get(API, params={"sort": "report_date:desc", "limit": sample}, timeout=30).json()
    lags = []
    for rec in doc.get("results", []):
        start, listed = _d(rec.get("recall_initiation_date")), _d(rec.get("report_date"))
        if start and listed and listed >= start:
            lags.append((listed - start).days)
    lags.sort()
    quartiles = statistics.quantiles(lags, n=4) if len(lags) >= 4 else [None, None, None]
    return {
        "measured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sample_size": len(lags),
        "median_days": int(statistics.median(lags)) if lags else None,
        "fastest_days": lags[0] if lags else None,
        "q3_days": int(quartiles[2]) if quartiles[2] is not None else None,
        "last_updated": doc.get("meta", {}).get("last_updated"),
        "note": "openFDA food enforcement feed: days from recall start to the record "
                "appearing, measured on its newest records. FDA foods only.",
    }


def check(firm: str, family: str, today: date | None = None) -> dict[str, Any]:
    """Is this recall in the data feed right now?"""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if family == "fsis":
        return {"in_feed": False, "feed_records": 0, "checked_at": now,
                "note": "This is a USDA meat or poultry notice. The FDA data feed "
                        "carries none of those, and this page has no feed of its own."}
    words = [w for w in re.findall(r"[A-Za-z0-9']+", firm or "")
             if w.lower() not in {"inc", "llc", "co", "company", "corp", "the", "ltd", "dba"}][:2]
    if not words:
        return {"in_feed": False, "feed_records": 0, "checked_at": now,
                "note": "The notice names no firm to look up in the data feed."}
    today = today or date.today()
    query = " AND ".join(f"recalling_firm:{w}" for w in words)
    try:
        resp = httpx.get(API, params={"search": query, "sort": "report_date:desc",
                                      "limit": 20}, timeout=30)
        results = resp.json().get("results", []) if resp.status_code == 200 else []
        updated = resp.json().get("meta", {}).get("last_updated") if resp.status_code == 200 else None
    except Exception as err:  # noqa: BLE001
        return {"in_feed": False, "feed_records": 0, "checked_at": now,
                "note": f"The data feed could not be reached ({str(err)[:80]})."}
    recent = [r for r in results
              if (_d(r.get("recall_initiation_date")) or date.min) >= today - timedelta(days=120)]
    name = " ".join(words)
    if recent:
        return {"in_feed": True, "feed_records": len(recent), "checked_at": now,
                "note": f"The data feed has {len(recent)} record(s) from {name} that began "
                        f"in the last 120 days."}
    return {"in_feed": False, "feed_records": 0, "checked_at": now,
            "note": f"The data feed has no record from {name} that began in the last 120 "
                    f"days" + (f" (feed last updated {updated})." if updated else ".")}
