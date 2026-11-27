from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from .. import repo
from ..db import new_id, utcnow
from ..deps import Container, container, rate_limit, sse_response
from ..schemas import ChatIn, EditIn, ImproveIn, RegenerateIn
from ..services import feedback as feedback_svc

router = APIRouter(prefix="/api", tags=["chat"])


def _require_text(text: str) -> str:
    if not text or not text.strip():
        raise HTTPException(400, "Message can't be empty.")
    return text


@router.post("/chat", dependencies=[Depends(rate_limit)])
async def chat(body: ChatIn, c: Container = Depends(container)):
    text = _require_text(body.message)
    now = utcnow()
    with c.db.session() as conn:
        if body.conversation_id:
            conv = conn.execute("SELECT * FROM conversations WHERE id = ?", (body.conversation_id,)).fetchone()
            if not conv:
                raise HTTPException(404, "Conversation not found.")
            cid = conv["id"]
        else:
            cid = new_id()
            conn.execute("INSERT INTO conversations(id, title, created_at, updated_at) VALUES (?,?,?,?)",
                         (cid, repo.title_from(text), now, now))
        has_messages = conn.execute("SELECT 1 FROM messages WHERE conversation_id = ? LIMIT 1", (cid,)).fetchone()
        if not has_messages:
            conn.execute("UPDATE conversations SET title = ? WHERE id = ?", (repo.title_from(text), cid))
        uid = new_id()
        conn.execute("INSERT INTO messages(id, conversation_id, role, content, status, created_at) VALUES (?,?,?,?,?,?)",
                     (uid, cid, "user", text, "complete", now))
        if body.attachment_ids:
            ids = list(dict.fromkeys(body.attachment_ids))
            marks = ",".join("?" * len(ids))
            cur = conn.execute(f"UPDATE attachments SET message_id = ? WHERE id IN ({marks}) AND message_id IS NULL", (uid, *ids))
            if cur.rowcount != len(ids):
                raise HTTPException(400, "One of the attachments is no longer available. Please attach it again.")
        conn.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now, cid))
        conv_row = conn.execute("SELECT * FROM conversations WHERE id = ?", (cid,)).fetchone()
        conversation = repo.conversation_dict(conv_row)
        user_message = repo.get_message(conn, uid)

    async def events():
        yield {"type": "conversation", "conversation": conversation}
        yield {"type": "user_message", "message": user_message}
        async for ev in c.chat.generate(conversation_id=cid, question_id=uid, research_mode=body.research):
            yield ev

    return sse_response(events())


def _load(conn, message_id: str):
    row = conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Message not found.")
    return row


@router.post("/messages/{mid}/regenerate", dependencies=[Depends(rate_limit)])
async def regenerate(mid: str, body: RegenerateIn | None = None, c: Container = Depends(container)):
    body = body or RegenerateIn()
    with c.db.session() as conn:
        row = _load(conn, mid)
        if row["role"] != "assistant" or row["kind"] != "normal":
            raise HTTPException(400, "Only the original assistant answer can be regenerated.")
        later_user = conn.execute(
            "SELECT 1 FROM messages WHERE conversation_id = ? AND role = 'user' AND seq > ? LIMIT 1", (row["conversation_id"], row["seq"])).fetchone()
        if later_user:
            raise HTTPException(409, "Only the latest answer can be regenerated.")
        cid, qid = row["conversation_id"], row["question_id"]
        if not qid:
            raise HTTPException(400, "This answer has no question to regenerate from.")
        # Remove the old answer and any improved versions that followed it.
        conn.execute("DELETE FROM messages WHERE conversation_id = ? AND seq >= ?", (cid, row["seq"]))

    async def events():
        async for ev in c.chat.generate(conversation_id=cid, question_id=qid, research_mode=body.research):
            yield ev

    return sse_response(events())


@router.post("/messages/{mid}/edit", dependencies=[Depends(rate_limit)])
async def edit_and_resend(mid: str, body: EditIn, c: Container = Depends(container)):
    text = _require_text(body.content)
    with c.db.session() as conn:
        row = _load(conn, mid)
        if row["role"] != "user":
            raise HTTPException(400, "Only your own messages can be edited.")
        cid = row["conversation_id"]
        first = conn.execute("SELECT id FROM messages WHERE conversation_id = ? AND role = 'user' ORDER BY seq LIMIT 1", (cid,)).fetchone()
        conn.execute("UPDATE messages SET content = ? WHERE id = ?", (text, mid))
        conn.execute("DELETE FROM messages WHERE conversation_id = ? AND seq > ?", (cid, row["seq"]))
        if first and first["id"] == mid:
            conn.execute("UPDATE conversations SET title = ? WHERE id = ?", (repo.title_from(text), cid))
        conn.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (utcnow(), cid))
        user_message = repo.get_message(conn, mid)

    async def events():
        yield {"type": "user_message", "message": user_message}
        async for ev in c.chat.generate(conversation_id=cid, question_id=mid, research_mode=body.research):
            yield ev

    return sse_response(events())


@router.post("/messages/{mid}/improve", dependencies=[Depends(rate_limit)])
async def improve(mid: str, body: ImproveIn, c: Container = Depends(container)):
    with c.db.session() as conn:
        row = _load(conn, mid)
        try:
            saved = feedback_svc.save_criticism(conn, mid, body.reasons, body.comment)
        except feedback_svc.FeedbackError as exc:
            raise HTTPException(exc.status, str(exc))
        cid, qid = row["conversation_id"], row["question_id"]
        if not qid:
            raise HTTPException(400, "This answer has no question to improve on.")
        previous = row["content"]

    mode = "on" if "Incorrect information" in saved["reasons"] and c.search is not None else body.research
    improvement = {"previous_answer": previous, "reasons": saved["reasons"], "comment": saved["comment"], "weaknesses": saved["weaknesses"]}

    async def events():
        async for ev in c.chat.generate(
            conversation_id=cid, question_id=qid, kind="improved", parent_id=mid, research_mode=mode, improvement=improvement
        ):
            yield ev

    return sse_response(events())
