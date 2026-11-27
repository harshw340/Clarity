"""Persisting good/bad feedback and turning it into learnable records."""
from __future__ import annotations

import re

from ..db import jdumps, jloads, new_id, utcnow
from .learning import classify_topic, clean_reasons, identify_weaknesses, short_context

THANKS = "Thanks for your feedback! This answer has been saved to improve future responses."


class FeedbackError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _load_assistant(conn, message_id: str):
    row = conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
    if not row:
        raise FeedbackError("Message not found.", 404)
    if row["role"] != "assistant":
        raise FeedbackError("Only assistant answers can be rated.")
    if row["status"] != "complete":
        raise FeedbackError("Only completed answers can be rated.")
    return row


def _question_text(conn, row) -> str:
    q = conn.execute("SELECT content FROM messages WHERE id = ?", (row["question_id"],)).fetchone() if row["question_id"] else None
    if q:
        return q["content"]
    prev = conn.execute(
        "SELECT content FROM messages WHERE conversation_id = ? AND role = 'user' AND seq < ? ORDER BY seq DESC LIMIT 1",
        (row["conversation_id"], row["seq"]),
    ).fetchone()
    return prev["content"] if prev else ""


def submit_feedback(conn, message_id: str, rating: str) -> dict:
    row = _load_assistant(conn, message_id)
    if rating not in ("good", "bad"):
        raise FeedbackError("Rating must be 'good' or 'bad'.")
    existing = conn.execute("SELECT * FROM feedback WHERE message_id = ?", (message_id,)).fetchone()
    now = utcnow()
    question = _question_text(conn, row)
    category = row["topic"] or classify_topic(question)

    if rating == "good":
        was_good = bool(existing and existing["rating"] == "good")
        conn.execute(
            """INSERT INTO feedback(message_id, rating, reasons, comment, created_at, updated_at) VALUES (?,?,?,?,?,?)
               ON CONFLICT(message_id) DO UPDATE SET rating='good', reasons='[]', comment='', updated_at=excluded.updated_at""",
            (message_id, "good", "[]", "", now, now),
        )
        sources = [
            {"title": s["title"], "url": s["url"], "domain": s["domain"]}
            for s in conn.execute("SELECT title, url, domain FROM sources WHERE message_id = ? ORDER BY idx", (message_id,))
        ]
        improved = row["kind"] == "improved"
        best = conn.execute("SELECT * FROM best_answers WHERE message_id = ?", (message_id,)).fetchone()
        if best:
            best_id = best["id"]
        else:
            best_id = new_id()
            # An improved answer the user then approves carries extra weight: it fixed a known mistake.
            conn.execute(
                """INSERT INTO best_answers(id, message_id, conversation_id, question, answer, context, category, quality_score,
                       research_used, is_improved, sources, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (best_id, message_id, row["conversation_id"], question, row["content"],
                 short_context(conn, row["conversation_id"], row["seq"]), category, 1.5 if improved else 1.0,
                 row["research_used"], int(improved), jdumps(sources), now, now),
            )
        if not was_good:
            # Reinforce the saved answers that were used to produce this (now approved) answer.
            used = conn.execute(
                "SELECT example_id FROM retrieval_log WHERE message_id = ? AND example_type = 'best_answer'", (message_id,)
            ).fetchall()
            for u in used:
                conn.execute(
                    "UPDATE best_answers SET helped_count = helped_count + 1, quality_score = MIN(quality_score + 0.25, 5), updated_at = ? WHERE id = ?",
                    (now, u["example_id"]),
                )
            # A change of mind from "bad" to "good" retires the unresolved correction record.
            conn.execute("DELETE FROM corrections WHERE message_id = ? AND improved_answer IS NULL", (message_id,))
        return {"rating": "good", "saved": True, "best_answer_id": best_id, "message": THANKS}

    # --- bad -------------------------------------------------------------
    conn.execute(
        """INSERT INTO feedback(message_id, rating, reasons, comment, created_at, updated_at) VALUES (?,?,?,?,?,?)
           ON CONFLICT(message_id) DO UPDATE SET rating='bad', updated_at=excluded.updated_at""",
        (message_id, "bad", "[]", "", now, now),
    )
    conn.execute("DELETE FROM best_answers WHERE message_id = ?", (message_id,))
    source_count = conn.execute("SELECT COUNT(*) c FROM sources WHERE message_id = ?", (message_id,)).fetchone()["c"]
    weaknesses = identify_weaknesses(question, row["content"], research_used=bool(row["research_used"]), source_count=source_count)
    corr = conn.execute("SELECT id FROM corrections WHERE message_id = ?", (message_id,)).fetchone()
    if corr:
        corr_id = corr["id"]
        conn.execute("UPDATE corrections SET weaknesses = ?, updated_at = ? WHERE id = ?", (jdumps(weaknesses), now, corr_id))
    else:
        corr_id = new_id()
        conn.execute(
            """INSERT INTO corrections(id, message_id, conversation_id, question, bad_answer, weaknesses, category, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (corr_id, message_id, row["conversation_id"], question, row["content"], jdumps(weaknesses), category, now, now),
        )
    return {"rating": "bad", "correction_id": corr_id, "weaknesses": weaknesses}


def save_criticism(conn, message_id: str, reasons, comment: str) -> dict:
    """Store the user's explanation of what was wrong (reasons + free text)."""
    row = _load_assistant(conn, message_id)
    fb = conn.execute("SELECT rating FROM feedback WHERE message_id = ?", (message_id,)).fetchone()
    if not fb or fb["rating"] != "bad":
        submit_feedback(conn, message_id, "bad")
    reasons = clean_reasons(reasons)
    comment = re.sub(r"\s+", " ", comment or "").strip()[:2000]
    now = utcnow()
    conn.execute("UPDATE feedback SET reasons = ?, comment = ?, updated_at = ? WHERE message_id = ?", (jdumps(reasons), comment, now, message_id))
    conn.execute("UPDATE corrections SET reasons = ?, criticism = ?, updated_at = ? WHERE message_id = ?", (jdumps(reasons), comment, now, message_id))
    corr = conn.execute("SELECT * FROM corrections WHERE message_id = ?", (message_id,)).fetchone()
    return {"reasons": reasons, "comment": comment, "weaknesses": jloads(corr["weaknesses"], [])}


def link_improvement(conn, bad_message_id: str, improved_message_id: str, improved_text: str) -> None:
    conn.execute(
        "UPDATE corrections SET improved_message_id = ?, improved_answer = ?, updated_at = ? WHERE message_id = ?",
        (improved_message_id, improved_text, utcnow(), bad_message_id),
    )


def clear_feedback(conn, message_id: str) -> None:
    """Withdraw a rating entirely (also removes the saved answer / unimproved correction)."""
    conn.execute("DELETE FROM feedback WHERE message_id = ?", (message_id,))
    conn.execute("DELETE FROM best_answers WHERE message_id = ?", (message_id,))
    conn.execute("DELETE FROM corrections WHERE message_id = ? AND improved_answer IS NULL", (message_id,))


def remove_best_answer(conn, best_answer_id: str) -> bool:
    row = conn.execute("SELECT message_id FROM best_answers WHERE id = ?", (best_answer_id,)).fetchone()
    if not row:
        return False
    conn.execute("DELETE FROM best_answers WHERE id = ?", (best_answer_id,))
    if row["message_id"]:
        conn.execute("DELETE FROM feedback WHERE message_id = ? AND rating = 'good'", (row["message_id"],))
    return True
