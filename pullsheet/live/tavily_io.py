"""Every web request the live watch makes goes through Tavily, and through here.

With ``TAVILY_API_KEY`` set, the official Python SDK is used. Without it, the
``tvly`` command-line client is used, which carries its own sign-in. Either way
the last good copy of every page is kept on disk, so a dropped connection shows
the last copy, marked as such, instead of nothing.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime, timezone
from typing import Any

from pullsheet.live import config

_lock = threading.Lock()
CALLS = {"extract": 0, "search": 0}


class TavilyError(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def mode() -> str:
    if os.getenv("TAVILY_API_KEY"):
        return "sdk"
    return "cli" if shutil.which("tvly") else "none"


def _count(kind: str) -> None:
    with _lock:
        CALLS[kind] += 1


def _cli(args: list[str], timeout: int) -> dict[str, Any]:
    exe = shutil.which("tvly")
    if not exe:
        raise TavilyError("Set TAVILY_API_KEY, or install and sign in to the tvly CLI.")
    proc = subprocess.run([exe, *args, "--json"], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout)
    if proc.returncode != 0 or not proc.stdout.strip():
        raise TavilyError((proc.stderr or proc.stdout or "tvly failed").strip()[:300])
    return json.loads(proc.stdout)


def _cache_path(url: str):
    return config.CACHE_DIR / (hashlib.sha1(url.encode()).hexdigest()[:20] + ".json")


def extract(url: str, depth: str = "advanced", timeout: int = 60) -> dict[str, Any]:
    """One page as markdown: ``{url, content, fetched_at, ms, from_cache}``."""
    started = time.monotonic()
    path = _cache_path(url)
    try:
        if mode() == "sdk":
            from tavily import TavilyClient

            try:
                doc = TavilyClient(api_key=os.environ["TAVILY_API_KEY"]).extract(
                    urls=[url], extract_depth=depth, format="markdown", timeout=timeout)
            except Exception:  # noqa: BLE001
                if not shutil.which("tvly"):
                    raise
                # The key was refused or the call failed: use the signed-in CLI.
                doc = _cli(["extract", url, "--extract-depth", depth], timeout + 15)
        else:
            doc = _cli(["extract", url, "--extract-depth", depth], timeout + 15)
        _count("extract")
        results = doc.get("results") or []
        if not results or not (results[0].get("raw_content") or "").strip():
            failed = doc.get("failed_results") or []
            raise TavilyError(f"Tavily returned no content for {url}: {str(failed)[:200]}")
        out = {"url": url, "content": results[0]["raw_content"], "fetched_at": _now(),
               "ms": int((time.monotonic() - started) * 1000), "from_cache": False}
        config.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(out), encoding="utf-8")
        return out
    except Exception as err:  # noqa: BLE001
        if path.exists():
            out = json.loads(path.read_text(encoding="utf-8"))
            out.update(from_cache=True, error=str(err)[:300],
                       ms=int((time.monotonic() - started) * 1000))
            return out
        raise TavilyError(str(err)[:300]) from err


_UNSAFE = re.compile(r'[&|<>^%"`]')


def search(query: str, max_results: int = 5, depth: str = "advanced",
           topic: str | None = None, time_range: str | None = None,
           include_domains: list[str] | None = None, timeout: int = 45) -> list[dict[str, Any]]:
    """Tavily Search. Returns the result list (title, url, content)."""
    query = _UNSAFE.sub(" ", query).strip()
    if mode() == "sdk":
        from tavily import TavilyClient

        kwargs: dict[str, Any] = {"max_results": max_results, "search_depth": depth}
        if topic:
            kwargs["topic"] = topic
        if time_range:
            kwargs["time_range"] = time_range
        if include_domains:
            kwargs["include_domains"] = include_domains
        try:
            doc = TavilyClient(api_key=os.environ["TAVILY_API_KEY"]).search(query, **kwargs)
            _count("search")
            return doc.get("results") or []
        except Exception:  # noqa: BLE001
            if not shutil.which("tvly"):
                raise
            # The key was refused or the call failed: use the signed-in CLI.
    args = ["search", query, "--depth", depth, "--max-results", str(max_results)]
    if topic:
        args += ["--topic", topic]
    if time_range:
        args += ["--time-range", time_range]
    if include_domains:
        args += ["--include-domains", ",".join(include_domains)]
    doc = _cli(args, timeout + 15)
    _count("search")
    if isinstance(doc, list):  # the CLI wraps multi-query output in a list
        doc = doc[0] if doc else {}
    return list(doc.get("results") or [])
