"""Learning analytics, computed only from stored records."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone


def compute_analytics(conn, days: int = 30) -> dict:
    one = lambda sql, *a: conn.execute(sql, a).fetchone()[0]

    conversations = one("SELECT COUNT(*) FROM conversations")
    answered = one("SELECT COUNT(*) FROM messages WHERE role='assistant' AND kind='normal' AND status='complete'")
    positive = one("SELECT COUNT(*) FROM feedback WHERE rating='good'")
    negative = one("SELECT COUNT(*) FROM feedback WHERE rating='bad'")
    improved = one("SELECT COUNT(*) FROM messages WHERE role='assistant' AND kind='improved' AND status='complete'")
    saved = one("SELECT COUNT(*) FROM best_answers")
    corrections = one("SELECT COUNT(*) FROM corrections")
    researched = one("SELECT COUNT(*) FROM messages WHERE role='assistant' AND status='complete' AND research_used=1")
    rated = positive + negative
    positive_pct = round(100 * positive / rated, 1) if rated else None

    topics = [
        {"topic": r["topic"], "count": r["c"]}
        for r in conn.execute(
            "SELECT topic, COUNT(*) c FROM messages WHERE role='user' AND topic IS NOT NULL GROUP BY topic ORDER BY c DESC, topic LIMIT 8"
        )
    ]

    start = (datetime.now(timezone.utc) - timedelta(days=days - 1)).strftime("%Y-%m-%d")
    by_day: dict[str, dict[str, int]] = {}
    for r in conn.execute(
        "SELECT substr(updated_at,1,10) d, rating, COUNT(*) c FROM feedback WHERE substr(updated_at,1,10) >= ? GROUP BY d, rating", (start,)
    ):
        by_day.setdefault(r["d"], {})[r["rating"]] = r["c"]
    trend = []
    for i in range(days):
        d = (datetime.now(timezone.utc) - timedelta(days=days - 1 - i)).strftime("%Y-%m-%d")
        trend.append({"date": d, "good": by_day.get(d, {}).get("good", 0), "bad": by_day.get(d, {}).get("bad", 0)})

    # Does using saved examples correlate with better ratings? Only reported when both groups have ratings.
    impact = None
    rows = conn.execute(
        """SELECT (m.examples_used > 0) AS informed, f.rating, COUNT(*) c
           FROM feedback f JOIN messages m ON m.id = f.message_id GROUP BY informed, f.rating"""
    ).fetchall()
    groups = {0: {"good": 0, "bad": 0}, 1: {"good": 0, "bad": 0}}
    for r in rows:
        groups[int(r["informed"])][r["rating"]] = r["c"]
    def pct(g):
        t = g["good"] + g["bad"]
        return {"rated": t, "positive_pct": round(100 * g["good"] / t, 1) if t else None}
    if groups[0]["good"] + groups[0]["bad"] and groups[1]["good"] + groups[1]["bad"]:
        impact = {"with_examples": pct(groups[1]), "without_examples": pct(groups[0])}
    informed_answers = one("SELECT COUNT(*) FROM messages WHERE role='assistant' AND status='complete' AND examples_used > 0")

    return {
        "totals": {
            "conversations": conversations,
            "questions_answered": answered,
            "positive": positive,
            "negative": negative,
            "improved_responses": improved,
            "positive_percentage": positive_pct,
            "saved_best_answers": saved,
            "recorded_corrections": corrections,
            "research_answers": researched,
            "answers_using_saved_examples": informed_answers,
        },
        "topics": topics,
        "trend": trend,
        "learning_impact": impact,
        "has_data": bool(conversations),
        "has_feedback": bool(rated),
    }
