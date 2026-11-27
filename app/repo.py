"""Row <-> JSON helpers shared by routes and services."""
from __future__ import annotations

from .db import jloads

DEFAULT_TITLE = "New chat"


def conversation_dict(row, message_count: int | None = None, snippet: str | None = None) -> dict:
    d = {
        "id": row["id"],
        "title": row["title"],
        "pinned": bool(row["pinned"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    if message_count is not None:
        d["message_count"] = message_count
    if snippet:
        d["snippet"] = snippet
    return d


def list_messages(conn, conversation_id: str) -> list[dict]:
    rows = conn.execute("SELECT * FROM messages WHERE conversation_id = ? ORDER BY seq", (conversation_id,)).fetchall()
    return hydrate_messages(conn, rows)


def hydrate_messages(conn, rows) -> list[dict]:
    if not rows:
        return []
    ids = [r["id"] for r in rows]
    marks = ",".join("?" * len(ids))

    sources: dict[str, list[dict]] = {}
    for s in conn.execute(f"SELECT * FROM sources WHERE message_id IN ({marks}) ORDER BY idx", ids):
        sources.setdefault(s["message_id"], []).append(
            {
                "idx": s["idx"], "title": s["title"], "url": s["url"], "domain": s["domain"], "snippet": s["snippet"],
                "published": s["published"], "reliability": s["reliability"], "fetched": bool(s["fetched"]),
            }
        )
    feedback = {
        f["message_id"]: {"rating": f["rating"], "reasons": jloads(f["reasons"], []), "comment": f["comment"], "updated_at": f["updated_at"]}
        for f in conn.execute(f"SELECT * FROM feedback WHERE message_id IN ({marks})", ids)
    }
    saved = {r["message_id"]: r["id"] for r in conn.execute(f"SELECT id, message_id FROM best_answers WHERE message_id IN ({marks})", ids)}
    attachments: dict[str, list[dict]] = {}
    for a in conn.execute(f"SELECT id, message_id, filename, size FROM attachments WHERE message_id IN ({marks})", ids):
        attachments.setdefault(a["message_id"], []).append({"id": a["id"], "filename": a["filename"], "size": a["size"]})

    learning: dict[str, dict] = {}
    log = conn.execute(
        f"""SELECT l.message_id, l.example_type, l.example_id, l.similarity,
                   COALESCE(b.question, c.question) AS question
            FROM retrieval_log l
            LEFT JOIN best_answers b ON l.example_type = 'best_answer' AND b.id = l.example_id
            LEFT JOIN corrections c ON l.example_type = 'correction' AND c.id = l.example_id
            WHERE l.message_id IN ({marks}) ORDER BY l.similarity DESC""",
        ids,
    ).fetchall()
    for l in log:
        bucket = learning.setdefault(l["message_id"], {"saved_answers": [], "corrections": []})
        item = {"id": l["example_id"], "question": l["question"] or "(removed)", "similarity": round(l["similarity"], 2)}
        bucket["saved_answers" if l["example_type"] == "best_answer" else "corrections"].append(item)

    out = []
    for r in rows:
        out.append(
            {
                "id": r["id"],
                "conversation_id": r["conversation_id"],
                "role": r["role"],
                "kind": r["kind"],
                "parent_id": r["parent_id"],
                "question_id": r["question_id"],
                "content": r["content"],
                "status": r["status"],
                "topic": r["topic"],
                "research_used": bool(r["research_used"]),
                "research_note": r["research_note"],
                "followups": jloads(r["followups"], []),
                "verification": jloads(r["verification"], None),
                "examples_used": r["examples_used"],
                "error": r["error"],
                "created_at": r["created_at"],
                "sources": sources.get(r["id"], []),
                "feedback": feedback.get(r["id"]),
                "saved_answer_id": saved.get(r["id"]),
                "attachments": attachments.get(r["id"], []),
                "learning": learning.get(r["id"]),
            }
        )
    return out


def get_message(conn, message_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
    return hydrate_messages(conn, [row])[0] if row else None


def get_setting(conn, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def get_attachments_for(conn, message_id: str) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT id, filename, text FROM attachments WHERE message_id = ? ORDER BY created_at", (message_id,))]


def build_history(conn, conversation_id: str, before_seq: int, max_chars: int = 28000, max_attach_chars: int = 60000) -> list[dict]:
    """Prior turns as chat messages.

    Where an answer was improved after criticism, the latest improved version replaces the
    original, so follow-up questions build on the best answer rather than the rejected one.
    """
    rows = conn.execute(
        "SELECT * FROM messages WHERE conversation_id = ? AND seq < ? ORDER BY seq", (conversation_id, before_seq)
    ).fetchall()
    improved_latest: dict[str, str] = {}
    for r in rows:
        if r["kind"] == "improved" and r["status"] == "complete" and r["parent_id"]:
            improved_latest[r["parent_id"]] = r["content"]
    # Resolve chains: improved-of-improved.
    parent_of = {r["id"]: r["parent_id"] for r in rows if r["kind"] == "improved"}
    final: dict[str, str] = {}
    for r in rows:
        if r["kind"] == "improved" and r["status"] == "complete":
            root = r["id"]
            while parent_of.get(root) in parent_of:
                root = parent_of[root]
            final[parent_of.get(root) or root] = r["content"]

    from .services.prompts import user_turn  # local import avoids a cycle

    history: list[dict] = []
    attach_budget = max_attach_chars
    for r in rows:
        if r["kind"] == "improved":
            continue
        if r["role"] == "user":
            atts = get_attachments_for(conn, r["id"])
            kept = []
            for a in atts:
                if attach_budget <= 0:
                    break
                text = a["text"][:attach_budget]
                attach_budget -= len(text)
                kept.append({"filename": a["filename"], "text": text})
            history.append({"role": "user", "content": user_turn(r["content"], kept, wrap=False)})
        elif r["status"] == "complete" and r["content"].strip():
            history.append({"role": "assistant", "content": final.get(r["id"]) or improved_latest.get(r["id"]) or r["content"]})
    # Chat APIs expect alternating roles starting with user: drop an unanswered trailing user turn pairing issues.
    cleaned: list[dict] = []
    for m in history:
        if cleaned and cleaned[-1]["role"] == m["role"]:
            if m["role"] == "user":
                cleaned[-1]["content"] += "\n\n" + m["content"]
            else:
                cleaned[-1] = m
            continue
        cleaned.append(m)
    while cleaned and cleaned[0]["role"] != "user":
        cleaned.pop(0)
    # Trim the oldest turns to stay within budget.
    total = sum(len(m["content"]) for m in cleaned)
    while cleaned and total > max_chars and len(cleaned) > 2:
        total -= len(cleaned.pop(0)["content"])
        while cleaned and cleaned[0]["role"] != "user":
            total -= len(cleaned.pop(0)["content"])
    return cleaned


def title_from(text: str) -> str:
    t = " ".join((text or "").split())
    t = t.strip("#*`>\"' ")
    if len(t) <= 48:
        return t or DEFAULT_TITLE
    cut = t[:48].rsplit(" ", 1)[0]
    return (cut or t[:48]) + "…"
