"""Every web request the live watch makes goes through Tavily, and through here.

The runtime integration is Tavily's official Python SDK (``tavily-python``).
A request is tried on each route in turn until one answers:

1. **sdk-keyless**: the SDK with no key. Tavily allows this for Search and
   Extract (the only two endpoints Sift calls) at a lower rate limit.
2. **sdk**: the SDK with ``TAVILY_API_KEY``, when one is set. It is the
   fallback, so the key's credits are spent only when the free route refuses.
   Set ``SIFT_TAVILY_KEY_FIRST=1`` to try the key first instead.
3. **cli**: a signed-in ``tvly`` command-line client, if one is on the PATH.
   Not the runtime; a last retry on a developer's machine.

After that comes the last good copy of the page kept on disk, so a dropped
connection shows the last copy, marked as such, instead of nothing.

A route that is refused for rate, quota or a bad key is skipped for a few
minutes, so a refusal is not paid for again before every request.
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
from typing import Any, Callable

from pullsheet.live import config

_lock = threading.Lock()
CALLS = {"extract": 0, "search": 0}
# Which route answered each request, so the screen can say how Tavily was reached.
VIA = {"sdk-keyless": 0, "sdk": 0, "cli": 0, "saved copy": 0}

PAUSE_SECONDS = 300
_paused: dict[str, float] = {}          # route -> monotonic time it is skipped until
_clients: dict[str, tuple[str, Any]] = {}
_REFUSALS = ("TavilyKeylessLimitError", "UsageLimitExceededError", "InvalidAPIKeyError",
             "ForbiddenError")


class TavilyError(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def routes() -> list[str]:
    """The routes a request is tried on, in order, leaving out any that are
    paused. If every route is paused they are all tried anyway."""
    order = ["sdk-keyless"]
    if os.getenv("TAVILY_API_KEY"):
        if os.getenv("SIFT_TAVILY_KEY_FIRST", "").strip().lower() in ("1", "true", "yes"):
            order.insert(0, "sdk")
        else:
            order.append("sdk")
    if shutil.which("tvly"):
        order.append("cli")
    now = time.monotonic()
    return [r for r in order if _paused.get(r, 0.0) <= now] or order


def mode() -> str:
    """The route the next request will try first."""
    return routes()[0]


def _count(kind: str, via: str) -> None:
    with _lock:
        CALLS[kind] += 1
        VIA[via] = VIA.get(via, 0) + 1


def _sdk(route: str) -> Any:
    """The SDK client for a route, rebuilt only if the key changes."""
    # An empty string, not None: given None the SDK reads TAVILY_API_KEY itself,
    # and the keyless route would quietly become the keyed one.
    key = (os.getenv("TAVILY_API_KEY") or "") if route == "sdk" else ""
    with _lock:
        cached = _clients.get(route)
        if cached is None or cached[0] != key:
            from tavily import TavilyClient

            cached = (key, TavilyClient(api_key=key))
            _clients[route] = cached
        return cached[1]


def _try(call: Callable[[str], dict[str, Any]]) -> tuple[dict[str, Any], str]:
    """Run ``call(route)`` on each route in turn. Returns the first answer and
    the route that gave it."""
    last: Exception | None = None
    for route in routes():
        try:
            return call(route), route
        except Exception as err:  # noqa: BLE001
            last = err
            if type(err).__name__ in _REFUSALS:
                _paused[route] = time.monotonic() + PAUSE_SECONDS
    raise TavilyError(str(last)[:300]) from last


def _cli(args: list[str], timeout: int) -> dict[str, Any]:
    exe = shutil.which("tvly")
    if not exe:
        raise TavilyError("There is no signed-in tvly client to fall back to.")
    proc = subprocess.run([exe, *args, "--json"], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout)
    if proc.returncode != 0 or not proc.stdout.strip():
        raise TavilyError((proc.stderr or proc.stdout or "tvly failed").strip()[:300])
    return json.loads(proc.stdout)


def _cache_path(url: str):
    return config.CACHE_DIR / (hashlib.sha1(url.encode()).hexdigest()[:20] + ".json")


def _same(a: str, b: str) -> bool:
    return a.rstrip("/").lower() == b.rstrip("/").lower()


def _fetch(urls: list[str], depth: str, timeout: int) -> tuple[dict[str, Any], str]:
    """Tavily Extract for up to 20 addresses in one request. Returns the raw
    response and the route that answered."""
    def call(route: str) -> dict[str, Any]:
        if route == "cli":
            doc = _cli(["extract", *urls, "--extract-depth", depth], timeout + 15)
        else:
            doc = _sdk(route).extract(urls=urls, extract_depth=depth, format="markdown",
                                      timeout=timeout)
        if not any((r.get("raw_content") or "").strip() for r in doc.get("results") or []):
            # An empty answer is a failed answer: let the next route try.
            raise TavilyError(f"Tavily returned no content: "
                              f"{str(doc.get('failed_results') or '')[:200]}")
        return doc

    return _try(call)


def _page(url: str, content: str, started: float, via: str) -> dict[str, Any]:
    out = {"url": url, "content": content, "fetched_at": _now(), "via": via,
           "ms": int((time.monotonic() - started) * 1000), "from_cache": False,
           "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest()}
    config.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    _cache_path(url).write_text(json.dumps(out), encoding="utf-8")
    return out


def _saved_copy(url: str, err: Exception, started: float) -> dict[str, Any]:
    path = _cache_path(url)
    if not path.exists():
        raise TavilyError(str(err)[:300]) from err
    out = json.loads(path.read_text(encoding="utf-8"))
    out.update(from_cache=True, error=str(err)[:300], via="saved copy",
               ms=int((time.monotonic() - started) * 1000))
    with _lock:
        VIA["saved copy"] += 1
    return out


def extract(url: str, depth: str = "advanced", timeout: int = 60) -> dict[str, Any]:
    """One page as markdown: ``{url, content, fetched_at, ms, via, from_cache}``."""
    started = time.monotonic()
    try:
        doc, via = _fetch([url], depth, timeout)
        _count("extract", via)
        return _page(url, doc["results"][0]["raw_content"], started, via)
    except Exception as err:  # noqa: BLE001
        return _saved_copy(url, err, started)


def extract_many(urls: list[str], depth: str = "advanced",
                 timeout: int = 60) -> dict[str, dict[str, Any] | Exception]:
    """Several pages in ONE Tavily Extract request (the endpoint takes up to 20).
    Returns a page, or the error for that page, under each address. A page the
    batch did not return is fetched again alone, then served from its saved copy."""
    started = time.monotonic()
    out: dict[str, dict[str, Any] | Exception] = {}
    try:
        doc, via = _fetch(urls, depth, timeout)
        _count("extract", via)
        for result in doc.get("results") or []:
            content = (result.get("raw_content") or "").strip()
            wanted = next((u for u in urls if _same(u, result.get("url") or "")), None)
            if wanted and content:
                out[wanted] = _page(wanted, result["raw_content"], started, via)
    except Exception:  # noqa: BLE001
        pass  # every page is retried on its own below
    for url in urls:
        if url not in out:
            try:
                out[url] = extract(url, depth, timeout)
            except Exception as err:  # noqa: BLE001
                out[url] = err
    return out


_UNSAFE = re.compile(r'[&|<>^%"`]')


def search(query: str, max_results: int = 5, depth: str = "advanced",
           topic: str | None = None, time_range: str | None = None,
           include_domains: list[str] | None = None, max_age_hours: int | None = None,
           timeout: int = 45) -> list[dict[str, Any]]:
    """Tavily Search. Returns the result list (title, url, content).

    ``max_age_hours`` is for a search that runs on a cadence: set it to the
    interval so a cached copy older than the last run is not returned."""
    query = _UNSAFE.sub(" ", query).strip()[:400]

    def call(route: str) -> dict[str, Any]:
        if route == "cli":
            args = ["search", query, "--depth", depth, "--max-results", str(max_results)]
            if topic:
                args += ["--topic", topic]
            if time_range:
                args += ["--time-range", time_range]
            if include_domains:
                args += ["--include-domains", ",".join(include_domains)]
            if max_age_hours is not None:
                args += ["--max-age-hours", str(max_age_hours)]
            doc = _cli(args, timeout + 15)
            if isinstance(doc, list):  # the CLI wraps multi-query output in a list
                doc = doc[0] if doc else {}
            return doc
        kwargs: dict[str, Any] = {"max_results": max_results, "search_depth": depth,
                                  "timeout": timeout}
        if topic:
            kwargs["topic"] = topic
        if time_range:
            kwargs["time_range"] = time_range
        if include_domains:
            kwargs["include_domains"] = include_domains
        if max_age_hours is not None:
            kwargs["max_age_hours"] = max_age_hours
        return _sdk(route).search(query, **kwargs)

    doc, via = _try(call)
    _count("search", via)
    return list(doc.get("results") or [])
