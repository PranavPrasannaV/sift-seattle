"""The pages that cover a Seattle kitchen, and how to list the notices on each.

Listing is plain code on purpose: a link is on the page or it is not. The model
is only asked to read a notice once code has found that it is new.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit

SOURCES: list[dict[str, Any]] = [
    {"key": "fsis", "agency": "USDA FSIS", "name": "Meat and poultry recalls",
     "url": "https://www.fsis.usda.gov/recalls", "scope": "national",
     "family": "fsis", "has_feed": False,
     "feed_note": "Not in the FDA data feed: it carries no meat or poultry"},
    {"key": "fda", "agency": "FDA", "name": "Recalls, withdrawals and safety alerts",
     "url": "https://www.fda.gov/safety/recalls-market-withdrawals-safety-alerts",
     "scope": "national", "family": "openfda", "has_feed": True,
     "feed_note": "Data feed exists but runs late"},
    {"key": "wa_doh", "agency": "Washington State Department of Health",
     "name": "Food recalls affecting Washington",
     "url": "https://doh.wa.gov/you-and-your-family/food-safety/recalls",
     "scope": "state", "family": "openfda", "has_feed": False,
     "feed_note": "No data feed"},
    {"key": "king_county", "agency": "Public Health - Seattle & King County",
     "name": "Outbreaks and recalls with King County cases",
     "url": "https://kingcounty.gov/en/dept/dph/health-safety/disease-illness/foodborne-illness-outbreaks",
     "scope": "county", "family": "openfda", "has_feed": False,
     "feed_note": "No data feed"},
]
BY_KEY = {s["key"]: s for s in SOURCES}

_LINK = re.compile(r"\[([^\]\n]{3,400})\]\(([^)\s]+)")
_FDA_NOTICE = re.compile(r"fda\.gov/safety/recalls-market-withdrawals-safety-alerts/[a-z0-9]", re.I)
_FDA_SKIP = re.compile(r"additional-information|archive|/enforcement-reports|/industry-guidance|major-product-recalls", re.I)
_OUTBREAK = re.compile(r"fda\.gov/food/outbreaks-foodborne-illness/[a-z0-9]|cdc\.gov/.+outbreak|doh\.wa\.gov/.+outbreak", re.I)


def clean_url(href: str, base: str) -> str:
    """Absolute, with tracking stripped and mailing-list redirects unwrapped."""
    wrapped = re.search(r"govdelivery\.com/CL0/(https?:%2F%2F[^/]+)", href)
    if wrapped:
        href = unquote(wrapped.group(1))
    parts = urlsplit(urljoin(base, href))
    return urlunsplit((parts.scheme, parts.netloc.lower(), parts.path.rstrip("/"), "", ""))


def _title(text: str) -> str:
    text = re.sub(r"\*+", "", text)
    text = re.sub(r"\s*\|\s*(FDA|USDA|FSIS)\s*$", "", text.strip())
    return re.sub(r"\s+", " ", text).strip()


def list_items(key: str, markdown: str) -> list[dict[str, str]]:
    """Every notice linked from a source page, in page order, without repeats."""
    base = BY_KEY[key]["url"]
    body = markdown
    marker = re.search(r"Last Update", markdown)
    if key == "wa_doh" and marker:
        body = markdown[marker.start():]

    out: dict[str, dict[str, str]] = {}
    for line in body.splitlines():
        for text, href in _LINK.findall(line):
            url = clean_url(href, base)
            title = _title(text)
            if key == "fsis":
                if "/recalls-alerts/" not in url or title.upper().startswith("ALERT:"):
                    continue
            elif key == "fda":
                if not _FDA_NOTICE.search(url) or _FDA_SKIP.search(url):
                    continue
                cells = [c.strip() for c in line.split("|")]
                if any(re.search(r"\b(Drugs|Medical Devices|Animal|Veterinary|Cosmetics|Biologics|Tobacco)\b", c)
                       for c in cells) and not any("Food" in c for c in cells):
                    continue  # not food. An empty type cell is kept: widen, never narrow.
                plain = [re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", c) for c in cells if c]
                if len(plain) >= 3:
                    title = _title(f"{plain[-1] if len(plain) < 6 else plain[5 if len(plain) > 5 else -1]}: {plain[1] if len(plain) > 1 else title}")
                    title = _title(" - ".join(dict.fromkeys(p for p in plain[:3] if p)))
            elif key == "wa_doh":
                if not (_FDA_NOTICE.search(url) or _OUTBREAK.search(url)
                        or "fsis.usda.gov/recalls-alerts/" in url
                        or ("recall" in title.lower() and "doh.wa.gov" not in url
                            and "issc.org/notices" not in url)):
                    continue
                if _FDA_SKIP.search(url):
                    continue
            elif key == "king_county":
                if not (_OUTBREAK.search(url) or _FDA_NOTICE.search(url)
                        or "fsis.usda.gov/recalls-alerts/" in url):
                    continue
            out.setdefault(url, {"url": url, "title": title[:240]})
    return list(out.values())


def main_text(markdown: str) -> str:
    """Drop the site navigation above the first top-level heading. Navigation
    only: nothing of the notice itself is cut."""
    hit = re.search(r"^# +\S", markdown, re.M)
    text = markdown[hit.start():] if hit and hit.start() > 400 else markdown
    for tail in (r"^#+ +Footer", r"^\*\*?Was this page helpful", r"^#+ +Follow FDA",
                 r"^Last Updated:", r"^#+ +Related Links"):
        cut = re.search(tail, text, re.M | re.I)
        if cut and cut.start() > 800:
            text = text[:cut.start()]
    return text.strip()


def pdf_links(markdown: str, base: str) -> list[str]:
    seen: list[str] = []
    for text, href in _LINK.findall(markdown):
        url = urljoin(base, href)
        if urlsplit(url).path.lower().endswith(".pdf") and re.search(
                r"product|list|label", f"{text} {url}", re.I) and url not in seen:
            seen.append(url)
    return seen
