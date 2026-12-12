"""Claude's part: read a recall notice, or a photographed case label, into fields.

Claude transcribes and judges reach. It never decides PULL or HELD: the fields
go to Sift's parser and matcher. Every code Claude returns is then checked by
plain code against the notice text, and a code that is not literally on the
page is dropped (``verify_codes``).
"""

from __future__ import annotations

import base64
import json
import re
import threading
import time
from typing import Any

import anthropic

from pullsheet.live import config

_lock = threading.Lock()
CALLS = {"count": 0, "input_tokens": 0, "output_tokens": 0}

_QV = {"type": "object", "additionalProperties": False, "required": ["value", "quote"],
       "properties": {"value": {"type": "string"}, "quote": {"type": "string"}}}
_STRS = {"type": "array", "items": {"type": "string"}}

NOTICE_SCHEMA: dict[str, Any] = {
    "type": "object", "additionalProperties": False,
    "required": ["is_food_recall", "recalling_firm", "agency_recall_number", "posted_date",
                 "hazard", "classification", "distribution", "reach", "products",
                 "establishment_numbers", "school_kitchen_note"],
    "properties": {
        "is_food_recall": {"type": "boolean"},
        "recalling_firm": _QV,
        "agency_recall_number": _QV,
        "posted_date": {"type": "string", "description": "YYYY-MM-DD, or empty"},
        "hazard": _QV,
        "classification": _QV,
        "distribution": _QV,
        "reach": {"type": "object", "additionalProperties": False,
                  "required": ["decision", "reason", "quote"],
                  "properties": {"decision": {"type": "string", "enum": ["yes", "no", "unclear"]},
                                 "reason": {"type": "string"}, "quote": {"type": "string"}}},
        "products": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["description", "brand", "size", "upcs", "lot_codes", "date_codes",
                         "item_codes", "quote"],
            "properties": {"description": {"type": "string"}, "brand": {"type": "string"},
                           "size": {"type": "string"}, "upcs": _STRS, "lot_codes": _STRS,
                           "date_codes": _STRS, "item_codes": _STRS,
                           "quote": {"type": "string"}}}},
        "establishment_numbers": _STRS,
        "school_kitchen_note": {"type": "string"},
    },
}

NOTICE_SYSTEM = """You read one government food recall or outbreak notice for a school kitchen in Seattle, Washington, and return its facts as JSON. A kitchen worker will walk to a shelf with what you return, so accuracy matters more than completeness.

Transcribe, never infer. Copy every code (UPC, GTIN, lot, batch, best-by or use-by date, item or product number, establishment number) character for character as printed in the notice. If the notice gives a range or says "all lots", put that wording in date_codes or the product's quote instead of expanding it into codes. If something is not stated, use an empty string or an empty list. Never fill a gap from memory of other recalls.

Each "quote" is a short verbatim excerpt from the notice that supports the value next to it, so a person can check your reading against the page.

products: one entry per distinct recalled product or pack size, with the codes that belong to that product only. description is the product's name and variety as it would be written on an invoice; leave out packaging colours, pack descriptions and codes. A best-by or use-by code stamped as one token (for example AUG0127PCA) identifies the production run on the box, so put it in lot_codes; put plain calendar dates (September 2, 2027) in date_codes. Keep each product's quote under fifteen words. If codes are given once for all products, repeat them on each product they apply to.

reach.decision answers "could this product be in a Washington kitchen?": "yes" when the notice says nationwide, names Washington, or was published by a Washington agency as affecting the state; "no" only when the notice lists the specific states or areas of distribution and Washington is not among them; otherwise "unclear". Unclear is treated as yes downstream, so do not guess "no".

classification.value is the recall class if the notice states one ("Class I", "Class II", "Class III"), otherwise empty.

school_kitchen_note: one plain sentence on whether this kind of product is the sort of thing a school kitchen stocks. This is context for the reader, not a decision."""

LABEL_SCHEMA: dict[str, Any] = {
    "type": "object", "additionalProperties": False, "required": ["rows", "note"],
    "properties": {
        "note": {"type": "string"},
        "rows": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["description", "brand", "manufacturer", "quantity", "unit",
                         "pack_size", "upc", "lot_code"],
            "properties": {"description": {"type": "string"}, "brand": {"type": "string"},
                           "manufacturer": {"type": "string"}, "quantity": {"type": "string"},
                           "unit": {"type": "string"}, "pack_size": {"type": "string"},
                           "upc": {"type": "string"}, "lot_code": {"type": "string"}}}},
    },
}

LABEL_SYSTEM = """You transcribe a photo of a food case label, a product package, or a delivery invoice into inventory rows for a kitchen. One row per distinct product. Copy characters exactly as printed: product name, brand, manufacturer, barcode digits (UPC or GTIN), lot or batch code, best-by date (put it in lot_code if there is no lot code), pack size, and quantity if the document states one. Use an empty string for anything not visible. Do not guess a digit you cannot read; say what was unreadable in "note"."""

BRANDS_SCHEMA: dict[str, Any] = {
    "type": "object", "additionalProperties": False, "required": ["summary", "brands"],
    "properties": {"summary": {"type": "string"},
                   "brands": {"type": "array", "items": {
                       "type": "object", "additionalProperties": False,
                       "required": ["name", "source_url"],
                       "properties": {"name": {"type": "string"},
                                      "source_url": {"type": "string"}}}}},
}


class ReadError(RuntimeError):
    pass


def _client() -> anthropic.Anthropic:
    return anthropic.Anthropic()


def _call(*, model: str, system: str, content: Any, schema: dict[str, Any],
          effort: str | None, max_tokens: int = 16000) -> tuple[dict[str, Any], str, dict[str, Any]]:
    """One structured-output request. Returns (parsed JSON, reasoning summary, meta)."""
    output_config: dict[str, Any] = {"format": {"type": "json_schema", "schema": schema}}
    if effort:
        output_config["effort"] = effort
    kwargs: dict[str, Any] = dict(
        model=model, max_tokens=max_tokens, system=system,
        messages=[{"role": "user", "content": content}],
        thinking={"type": "adaptive", "display": "summarized"},
        output_config=output_config,
    )
    client = _client()
    started = time.monotonic()
    try:
        # A safety decline on the newest model re-runs on a fallback model
        # inside the same call instead of stopping the watcher.
        resp = client.beta.messages.create(
            betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs)
    except (anthropic.BadRequestError, anthropic.NotFoundError, TypeError):
        resp = client.messages.create(**kwargs)
    ms = int((time.monotonic() - started) * 1000)

    with _lock:
        CALLS["count"] += 1
        CALLS["input_tokens"] += resp.usage.input_tokens or 0
        CALLS["output_tokens"] += resp.usage.output_tokens or 0

    if resp.stop_reason == "refusal":
        raise ReadError("Claude declined to read this notice.")
    if resp.stop_reason == "max_tokens":
        raise ReadError("Claude's answer was cut off before it finished.")
    text = next((b.text for b in resp.content if b.type == "text"), "")
    reasoning = "\n\n".join(getattr(b, "thinking", "") or "" for b in resp.content
                            if b.type == "thinking").strip()
    try:
        data = json.loads(text)
    except ValueError as err:
        raise ReadError("Claude did not return valid JSON.") from err
    meta = {"model": resp.model, "ms": ms, "input_tokens": resp.usage.input_tokens,
            "output_tokens": resp.usage.output_tokens}
    return data, reasoning, meta


def read_notice(text: str, url: str, seen_on: str) -> tuple[dict[str, Any], str, dict[str, Any]]:
    content = (f"Notice address: {url}\nSeen on: {seen_on}\n\n"
               f"<notice>\n{text}\n</notice>")
    return _call(model=config.READ_MODEL, system=NOTICE_SYSTEM, content=content,
                 schema=NOTICE_SCHEMA, effort=config.READ_EFFORT)


def read_label(image: bytes, media_type: str | None) -> tuple[dict[str, Any], dict[str, Any]]:
    media_type = media_type if media_type in ("image/jpeg", "image/png", "image/webp",
                                              "image/gif") else "image/jpeg"
    content = [
        {"type": "image", "source": {"type": "base64", "media_type": media_type,
                                     "data": base64.standard_b64encode(image).decode()}},
        {"type": "text", "text": "Transcribe this into inventory rows."},
    ]
    data, _reasoning, meta = _call(model=config.READ_MODEL, system=LABEL_SYSTEM,
                                   content=content, schema=LABEL_SCHEMA,
                                   effort=config.READ_EFFORT)
    return data, meta


def brands_for_firm(firm: str, results: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Which brand names does this firm sell under? From Tavily results only."""
    pages = "\n\n".join(f"<result url=\"{r.get('url')}\">\n{r.get('title')}\n"
                        f"{(r.get('content') or '')[:1500]}\n</result>" for r in results)
    system = ("From the search results only, list the consumer or food-service brand names "
              "that the named company makes or sells under. Give the result address each "
              "brand came from, at most twelve brands. If the results do not say, return an empty list. One "
              "sentence of summary.")
    data, _r, meta = _call(model=config.SMALL_MODEL, system=system,
                           content=f"Company: {firm}\n\n{pages}", schema=BRANDS_SCHEMA,
                           effort=None, max_tokens=6000)
    return data, meta


# Plain-code check on what the model returned

def _squash(value: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", value.upper())


def verify_codes(fields: dict[str, Any], notice_text: str) -> list[dict[str, str]]:
    """Remove every code that is not literally in the notice. Returns what was
    dropped. A dropped code can only make Sift hold more, never pull less: a
    product left with no codes is matched by name and firm, which is HELD."""
    haystack = _squash(notice_text)
    dropped: list[dict[str, str]] = []
    for product in fields.get("products") or []:
        for kind in ("upcs", "lot_codes", "item_codes"):
            kept = []
            for code in product.get(kind) or []:
                key = _squash(str(code))
                if len(key) >= 3 and key in haystack:
                    kept.append(str(code).strip())
                else:
                    dropped.append({"kind": kind, "code": str(code),
                                    "product": product.get("description", "")})
            product[kind] = kept
    fields["dropped_codes"] = dropped
    return dropped


def code_info(product: dict[str, Any]) -> str:
    """The product's codes as one line of text, in the wording Sift's existing
    parser (recalls/parse.py) already reads. The parser, not the model, decides
    what counts as a code."""
    parts: list[str] = []
    for upc in product.get("upcs") or []:
        digits = re.sub(r"\D", "", upc)
        if len(digits) == 14:
            parts.append(f"GTIN {digits}")
        elif digits:
            parts.append(f"UPC {digits}")
    lots = list(product.get("lot_codes") or [])
    dates = []
    for stamp in product.get("date_codes") or []:
        # A stamped best-by code (AUG0127PCA) is what a kitchen writes in its lot
        # column, so it is matched as a lot. A calendar date stays a date.
        if re.fullmatch(r"(?=.*\d)(?=.*[A-Za-z])[A-Za-z0-9\-]{6,}", stamp.strip()):
            lots.append(stamp.strip())
        else:
            dates.append(stamp)
    # One labelled entry per lot: Sift's parser reads a bounded stretch of text
    # after each label, so a long list under one label would be cut short.
    parts += [f"LOT {lot}" for lot in dict.fromkeys(lots)]
    parts += [f"ITEM # {code}" for code in product.get("item_codes") or []]
    parts += [f"BEST BY {d}" for d in dates]
    return "; ".join(parts)
