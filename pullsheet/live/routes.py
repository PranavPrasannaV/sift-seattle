"""JSON for the live watch screen. Thin: every route delegates."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, UploadFile
from pydantic import BaseModel

from pullsheet.live import pipeline, reader, store

router = APIRouter(prefix="/api/v1/live")


class ReplayRequest(BaseModel):
    notice_id: int | None = None


class RowsRequest(BaseModel):
    rows: list[dict[str, Any]] = []


class SignRequest(BaseModel):
    actor: str = ""
    note: str | None = None


@router.get("/state")
def live_state() -> dict[str, Any]:
    conn = store.connect()
    try:
        return pipeline.state(conn)
    finally:
        conn.close()


@router.get("/notices/{notice_id}")
def live_notice(notice_id: int) -> dict[str, Any]:
    conn = store.connect()
    try:
        detail = pipeline.notice_detail(conn, notice_id)
    finally:
        conn.close()
    if detail is None:
        raise HTTPException(404, f"no notice {notice_id}")
    return detail


@router.post("/check")
def live_check() -> dict[str, Any]:
    pipeline.wake()
    return {"started": True}


@router.post("/replay")
def live_replay(payload: ReplayRequest | None = None) -> dict[str, Any]:
    conn = store.connect()
    try:
        forgotten = pipeline.forget(conn, (payload or ReplayRequest()).notice_id)
    finally:
        conn.close()
    pipeline.wake()
    return {"ok": forgotten is not None, "notice_id": forgotten}


@router.post("/notices/{notice_id}/match")
def live_match_anyway(notice_id: int) -> dict[str, Any]:
    """A person overrules a "does not reach Washington" reading. Widening only."""
    conn = store.connect()
    try:
        pipeline.process_notice(conn, notice_id, force=True)
    finally:
        conn.close()
    return {"ok": True}


@router.post("/matches/{match_id}/{action}")
def live_sign(match_id: int, action: str, payload: SignRequest | None = None) -> dict[str, Any]:
    """A named person signs one line of the sheet. The line can stand for
    several matches (one shelf item against several products in one notice);
    each is signed through Sift's own audited writer, which refuses an empty
    name. Nothing here writes a decision itself."""
    from pullsheet import app as app_module

    if action not in ("confirm-pulled", "clear"):
        raise HTTPException(404, "unknown action")
    body = payload or SignRequest()
    conn = store.connect()
    try:
        ids = pipeline.sign_line(conn, match_id)
    finally:
        conn.close()
    if not ids:
        raise HTTPException(404, f"no match {match_id}")
    for one in ids:
        if action == "clear":
            app_module.clear_match(one, actor=body.actor, note=body.note or "")
        else:
            app_module.confirm_pulled(one, actor=body.actor)
    return {"ok": True, "signed": len(ids), "actor": body.actor.strip()}


@router.post("/kitchen/photo")
async def kitchen_photo(file: UploadFile) -> dict[str, Any]:
    """Claude transcribes a case label or invoice. Nothing is saved until a
    person has looked at the rows and sent them to /kitchen/rows."""
    try:
        data, _meta = reader.read_label(await file.read(), file.content_type)
    except Exception as err:  # noqa: BLE001
        raise HTTPException(502, f"The photo could not be read: {str(err)[:200]}") from err
    rows = [{"storage_location": "", **row} for row in data.get("rows") or []]
    return {"rows": rows, "note": data.get("note") or ""}


@router.post("/kitchen/rows")
def kitchen_rows(payload: RowsRequest) -> dict[str, Any]:
    from pullsheet import app as app_module

    conn = store.connect()
    try:
        return pipeline.add_kitchen_rows(conn, payload.rows, app_module.UPLOADS)
    finally:
        conn.close()
