from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from .. import repo
from ..db import new_id, utcnow
from ..deps import Container, container
from ..schemas import ConversationCreate, ConversationPatch

router = APIRouter(prefix="/api/conversations", tags=["conversations"])


def _like(term: str) -> str:
    return "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


@router.get("")
def list_conversations(q: str | None = Query(default=None, max_length=200), c: Container = Depends(container)):
    with c.db.session() as conn:
        counts = {r["conversation_id"]: r["n"] for r in conn.execute(
            "SELECT conversation_id, COUNT(*) n FROM messages GROUP BY conversation_id")}
        if q and q.strip():
            term = _like(q.strip())
            rows = conn.execute(
                """SELECT DISTINCT c.* FROM conversations c LEFT JOIN messages m ON m.conversation_id = c.id
                   WHERE c.title LIKE ? ESCAPE '\\' OR m.content LIKE ? ESCAPE '\\'
                   ORDER BY c.pinned DESC, c.updated_at DESC LIMIT 100""", (term, term)).fetchall()
            out = []
            for r in rows:
                snip = None
                if q.strip().lower() not in r["title"].lower():
                    m = conn.execute(
                        "SELECT content FROM messages WHERE conversation_id = ? AND content LIKE ? ESCAPE '\\' LIMIT 1", (r["id"], term)).fetchone()
                    if m:
                        text = " ".join(m["content"].split())
                        i = text.lower().find(q.strip().lower())
                        start = max(0, i - 30)
                        snip = ("…" if start else "") + text[start:start + 110] + "…"
                out.append(repo.conversation_dict(r, counts.get(r["id"], 0), snip))
            return {"conversations": out}
        rows = conn.execute("SELECT * FROM conversations ORDER BY pinned DESC, updated_at DESC LIMIT 500").fetchall()
        return {"conversations": [repo.conversation_dict(r, counts.get(r["id"], 0)) for r in rows]}


@router.post("", status_code=201)
def create_conversation(body: ConversationCreate, c: Container = Depends(container)):
    now = utcnow()
    cid = new_id()
    with c.db.session() as conn:
        conn.execute("INSERT INTO conversations(id, title, created_at, updated_at) VALUES (?,?,?,?)",
                     (cid, (body.title or "").strip() or repo.DEFAULT_TITLE, now, now))
        row = conn.execute("SELECT * FROM conversations WHERE id = ?", (cid,)).fetchone()
        return repo.conversation_dict(row, 0)


def _get(conn, cid: str):
    row = conn.execute("SELECT * FROM conversations WHERE id = ?", (cid,)).fetchone()
    if not row:
        raise HTTPException(404, "Conversation not found.")
    return row


@router.get("/{cid}")
def get_conversation(cid: str, c: Container = Depends(container)):
    with c.db.session() as conn:
        row = _get(conn, cid)
        messages = repo.list_messages(conn, cid)
        return {"conversation": repo.conversation_dict(row, len(messages)), "messages": messages}


@router.patch("/{cid}")
def patch_conversation(cid: str, body: ConversationPatch, c: Container = Depends(container)):
    with c.db.session() as conn:
        _get(conn, cid)
        if body.title is not None:
            conn.execute("UPDATE conversations SET title = ? WHERE id = ?", (body.title, cid))
        if body.pinned is not None:
            conn.execute("UPDATE conversations SET pinned = ? WHERE id = ?", (int(body.pinned), cid))
        return repo.conversation_dict(_get(conn, cid))


@router.delete("/{cid}", status_code=204)
def delete_conversation(cid: str, c: Container = Depends(container)):
    with c.db.session() as conn:
        _get(conn, cid)
        conn.execute("DELETE FROM conversations WHERE id = ?", (cid,))
    return Response(status_code=204)


@router.post("/{cid}/clear")
def clear_conversation(cid: str, c: Container = Depends(container)):
    """Delete every message in the conversation but keep the conversation itself."""
    with c.db.session() as conn:
        _get(conn, cid)
        conn.execute("DELETE FROM messages WHERE conversation_id = ?", (cid,))
        conn.execute("UPDATE conversations SET updated_at = ?, title = ? WHERE id = ?", (utcnow(), repo.DEFAULT_TITLE, cid))
        return repo.conversation_dict(_get(conn, cid), 0)


@router.get("/{cid}/export")
def export_conversation(cid: str, format: str = Query(default="md", pattern="^(md|json)$"), c: Container = Depends(container)):
    with c.db.session() as conn:
        conv = _get(conn, cid)
        messages = repo.list_messages(conn, cid)
    safe = "".join(ch if ch.isalnum() or ch in "-_ " else "" for ch in conv["title"]).strip().replace(" ", "-")[:40] or "conversation"
    if format == "json":
        body = json.dumps({"conversation": repo.conversation_dict(conv), "messages": messages}, indent=2, ensure_ascii=False)
        return Response(body, media_type="application/json", headers={"Content-Disposition": f'attachment; filename="{safe}.json"'})
    lines = [f"# {conv['title']}", "", f"_Exported from Clarity · {utcnow()[:10]}_", ""]
    for m in messages:
        who = "You" if m["role"] == "user" else ("Clarity · Improved Response" if m["kind"] == "improved" else "Clarity")
        lines += [f"## {who}", "", m["content"] or "_(no content)_", ""]
        if m["sources"]:
            lines.append("**Sources**")
            lines += [f"{s['idx']}. [{s['title']}]({s['url']})" + (f" ({s['published']})" if s["published"] else "") for s in m["sources"]]
            lines.append("")
    return Response("\n".join(lines), media_type="text/markdown", headers={"Content-Disposition": f'attachment; filename="{safe}.md"'})
