from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File
from fastapi.responses import Response

from .. import repo
from ..db import new_id, utcnow
from ..deps import Container, container
from ..schemas import SettingsIn
from ..services.analytics import compute_analytics
from ..services.attachments import AttachmentError, extract_attachment_text

router = APIRouter(prefix="/api", tags=["system"])

DEFAULTS = {"display_name": "", "default_research": "auto", "learning_enabled": "1", "custom_instructions": ""}


@router.get("/health")
def health():
    return {"status": "ok"}


@router.get("/config")
def config(c: Container = Depends(container)):
    """Capabilities only. Never includes keys, model names or provider details."""
    s = c.settings
    return {
        "ai": {"mode": "demo" if s.llm_is_demo else "live"},
        "research": {"configured": s.research_configured},
        "limits": {
            "max_message_chars": s.max_message_chars,
            "max_attachment_bytes": s.max_attachment_bytes,
        },
        "attachments": {"extensions": [".txt", ".md", ".csv", ".json", ".py", ".js", ".ts", ".java", ".c", ".cpp", ".html", ".css", ".sql", ".pdf", ".docx"]},
    }


def _settings(conn) -> dict:
    out = {k: repo.get_setting(conn, k, v) for k, v in DEFAULTS.items()}
    return {
        "display_name": out["display_name"],
        "default_research": out["default_research"] if out["default_research"] in ("auto", "on", "off") else "auto",
        "learning_enabled": out["learning_enabled"] == "1",
        "custom_instructions": out["custom_instructions"],
    }


@router.get("/settings")
def get_settings(c: Container = Depends(container)):
    with c.db.session() as conn:
        return _settings(conn)


@router.put("/settings")
def put_settings(body: SettingsIn, c: Container = Depends(container)):
    with c.db.session() as conn:
        updates = {
            "display_name": body.display_name.strip() if body.display_name is not None else None,
            "default_research": body.default_research,
            "learning_enabled": ("1" if body.learning_enabled else "0") if body.learning_enabled is not None else None,
            "custom_instructions": body.custom_instructions.strip() if body.custom_instructions is not None else None,
        }
        for k, v in updates.items():
            if v is not None:
                conn.execute("INSERT INTO settings(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (k, v))
        return _settings(conn)


@router.get("/analytics")
def analytics(c: Container = Depends(container)):
    with c.db.session() as conn:
        return compute_analytics(conn)


@router.post("/attachments", status_code=201)
async def upload_attachment(file: UploadFile = File(...), c: Container = Depends(container)):
    s = c.settings
    data = await file.read(s.max_attachment_bytes + 1)
    if len(data) > s.max_attachment_bytes:
        raise HTTPException(413, f"That file is too large (limit {s.max_attachment_bytes // (1024 * 1024)} MB).")
    name = (file.filename or "file").replace("\\", "/").split("/")[-1][:120] or "file"
    try:
        mime, text, truncated = extract_attachment_text(name, data, s.max_attachment_chars)
    except AttachmentError as exc:
        raise HTTPException(415, str(exc))
    aid = new_id()
    with c.db.session() as conn:
        conn.execute("INSERT INTO attachments(id, filename, mime, size, text, created_at) VALUES (?,?,?,?,?,?)",
                     (aid, name, mime, len(data), text, utcnow()))
    return {"id": aid, "filename": name, "size": len(data), "characters": len(text), "truncated": truncated}


@router.delete("/attachments/{aid}", status_code=204)
def delete_attachment(aid: str, c: Container = Depends(container)):
    with c.db.session() as conn:
        conn.execute("DELETE FROM attachments WHERE id = ? AND message_id IS NULL", (aid,))
    return Response(status_code=204)


@router.get("/export")
def export_all(c: Container = Depends(container)):
    with c.db.session() as conn:
        convs = conn.execute("SELECT * FROM conversations ORDER BY created_at").fetchall()
        data = {
            "exported_at": utcnow(),
            "conversations": [{"conversation": repo.conversation_dict(r), "messages": repo.list_messages(conn, r["id"])} for r in convs],
            "best_answers": [dict(r) for r in conn.execute("SELECT * FROM best_answers")],
            "corrections": [dict(r) for r in conn.execute("SELECT * FROM corrections")],
            "settings": _settings(conn),
        }
    return Response(json.dumps(data, indent=2, ensure_ascii=False), media_type="application/json",
                    headers={"Content-Disposition": 'attachment; filename="clarity-export.json"'})


@router.delete("/data")
def clear_data(scope: str = Query(pattern="^(conversations|learning|all)$"), c: Container = Depends(container)):
    with c.db.session() as conn:
        if scope in ("conversations", "all"):
            conn.execute("DELETE FROM conversations")
            conn.execute("DELETE FROM attachments")
        if scope in ("learning", "all"):
            conn.execute("DELETE FROM best_answers")
            conn.execute("DELETE FROM corrections")
            conn.execute("DELETE FROM retrieval_log")
            conn.execute("DELETE FROM feedback")
        if scope == "all":
            conn.execute("DELETE FROM settings")
    return {"cleared": scope}
