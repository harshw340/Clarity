from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

import re

from ..db import jloads
from ..deps import Container, container
from ..services import feedback as svc

router = APIRouter(prefix="/api/best-answers", tags=["best-answers"])


def _preview(answer: str, limit: int = 240) -> str:
    """Plain-text teaser: code blocks become a marker, Markdown punctuation is removed."""
    text = re.sub(r"```.*?```", " [code] ", answer or "", flags=re.S)
    text = re.sub(r"^\s{0,3}#{1,6}\s*", "", text, flags=re.M)
    text = re.sub(r"[*_`>]+|\[(\d{1,2})\]", "", text)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _item(r, full: bool = False) -> dict:
    d = {
        "id": r["id"],
        "question": r["question"],
        "category": r["category"],
        "quality_score": round(r["quality_score"], 2),
        "times_used": r["times_used"],
        "helped_count": r["helped_count"],
        "research_used": bool(r["research_used"]),
        "is_improved": bool(r["is_improved"]),
        "conversation_id": r["conversation_id"],
        "message_id": r["message_id"],
        "created_at": r["created_at"],
        "preview": _preview(r["answer"]),
    }
    if full:
        d["answer"] = r["answer"]
        d["sources"] = jloads(r["sources"], [])
    return d


@router.get("")
def list_best(
    q: str | None = Query(default=None, max_length=200),
    category: str | None = Query(default=None, max_length=60),
    sort: str = Query(default="quality", pattern="^(quality|recent|used)$"),
    c: Container = Depends(container),
):
    order = {"quality": "quality_score DESC, created_at DESC", "recent": "created_at DESC", "used": "times_used DESC, quality_score DESC"}[sort]
    where, params = [], []
    if category:
        where.append("category = ?")
        params.append(category)
    if q and q.strip():
        term = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where.append("(question LIKE ? ESCAPE '\\' OR answer LIKE ? ESCAPE '\\')")
        params += [term, term]
    sql = "SELECT * FROM best_answers" + (" WHERE " + " AND ".join(where) if where else "") + f" ORDER BY {order} LIMIT 500"
    with c.db.session() as conn:
        rows = conn.execute(sql, params).fetchall()
        stats = conn.execute(
            "SELECT COUNT(*) n, COALESCE(AVG(quality_score),0) avg_q, COALESCE(SUM(times_used),0) used, COALESCE(SUM(helped_count),0) helped FROM best_answers"
        ).fetchone()
        cats = [{"category": r["category"], "count": r["n"]} for r in conn.execute(
            "SELECT category, COUNT(*) n FROM best_answers GROUP BY category ORDER BY n DESC")]
        good = conn.execute("SELECT COUNT(*) FROM feedback WHERE rating='good'").fetchone()[0]
        bad = conn.execute("SELECT COUNT(*) FROM feedback WHERE rating='bad'").fetchone()[0]
    return {
        "items": [_item(r) for r in rows],
        "stats": {
            "total": stats["n"], "average_quality": round(stats["avg_q"], 2), "times_used": stats["used"],
            "times_helped": stats["helped"], "categories": cats, "positive_feedback": good, "negative_feedback": bad,
        },
    }


@router.get("/{bid}")
def get_best(bid: str, c: Container = Depends(container)):
    with c.db.session() as conn:
        r = conn.execute("SELECT * FROM best_answers WHERE id = ?", (bid,)).fetchone()
        if not r:
            raise HTTPException(404, "Saved answer not found.")
        item = _item(r, full=True)
        if r["conversation_id"]:
            conv = conn.execute("SELECT title FROM conversations WHERE id = ?", (r["conversation_id"],)).fetchone()
            item["conversation_title"] = conv["title"] if conv else None
        return item


@router.delete("/{bid}", status_code=204)
def delete_best(bid: str, c: Container = Depends(container)):
    with c.db.session() as conn:
        if not svc.remove_best_answer(conn, bid):
            raise HTTPException(404, "Saved answer not found.")
    return Response(status_code=204)
