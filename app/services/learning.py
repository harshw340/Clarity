"""Feedback-learning engine.

What "learning" means here (and what it does not):

* Answers the user marks **Good** are stored in ``best_answers`` with a quality score.
* Answers marked **Needs Improvement** are stored in ``corrections`` together with the
  user's criticism, automatically detected weaknesses and, once generated, the improved
  answer.
* Before every new answer, the most similar saved answers and corrections are retrieved
  with a TF-IDF cosine similarity over the question text and injected into the prompt as
  reference material and lessons.

The underlying language model is **not** retrained. Improvement comes from retrieval and
prompt guidance. Retrieval is lexical (TF-IDF with light stemming and bigrams), which is
dependable, dependency-free and easy to inspect.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

from ..db import jloads, utcnow

# ---------------------------------------------------------------------------
# Text processing
# ---------------------------------------------------------------------------
STOPWORDS = set(
    """a an the and or but if then else of to in on at by for with about as into like from up down out over
    is are was were be been being am do does did doing have has had having it its this that these those
    i me my mine we our you your he she they them his her their what which who whom whose when where why how
    can could would should will shall may might must please tell explain describe give show help want need
    know let lets make get got some any more most other such no not only own same so than too very just
    also there here again once now using use used write create generate""".split()
)

_WORD = re.compile(r"[a-z0-9][a-z0-9+#.]*[a-z0-9+#]|[a-z0-9]")


def _stem(word: str) -> str:
    if len(word) <= 3:
        return word
    for suffix, repl in (("ies", "y"), ("sses", "ss"), ("ing", ""), ("edly", ""), ("ed", ""), ("es", ""), ("s", ""), ("ly", "")):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            if suffix == "s" and word.endswith("ss"):
                continue
            return word[: -len(suffix)] + repl
    return word


def tokenize(text: str) -> list[str]:
    words = [_stem(w.rstrip(".")) for w in _WORD.findall((text or "").lower())]
    words = [w for w in words if w and w not in STOPWORDS]
    bigrams = [f"{a}_{b}" for a, b in zip(words, words[1:])]
    return words + bigrams


def _vector(tokens: list[str], idf: dict[str, float]) -> dict[str, float]:
    tf = Counter(tokens)
    vec = {t: (1 + math.log(c)) * idf.get(t, 1.0) for t, c in tf.items()}
    norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
    return {t: v / norm for t, v in vec.items()}


def _cosine(a: dict[str, float], b: dict[str, float]) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(v * b.get(t, 0.0) for t, v in a.items())


def rank_by_similarity(query: str, docs: list[tuple[str, str]]) -> list[tuple[str, float]]:
    """Return ``[(doc_id, similarity)]`` for ``docs=[(id, text)]``, most similar first."""
    if not docs:
        return []
    q_tokens = tokenize(query)
    if not q_tokens:
        return []
    doc_tokens = [(doc_id, tokenize(text)) for doc_id, text in docs]
    n = len(doc_tokens) + 1
    df: Counter = Counter()
    for _, toks in doc_tokens:
        df.update(set(toks))
    df.update(set(q_tokens))
    idf = {t: math.log((n + 1) / (c + 1)) + 1.0 for t, c in df.items()}
    qv = _vector(q_tokens, idf)
    scored = [(doc_id, _cosine(qv, _vector(toks, idf))) for doc_id, toks in doc_tokens if toks]
    scored.sort(key=lambda x: x[1], reverse=True)
    return scored


def similarity(a: str, b: str) -> float:
    """Direct similarity between two texts (used to detect repeated answers)."""
    ranked = rank_by_similarity(a, [("x", b)])
    return ranked[0][1] if ranked else 0.0


# ---------------------------------------------------------------------------
# Topic classification
# ---------------------------------------------------------------------------
TOPICS: dict[str, list[str]] = {
    "Programming": [
        "code", "coding", "program", "programming", "function", "python", "javascript", "typescript", "java",
        "c++", "c#", "rust", "golang", "sql", "api", "bug", "debug", "error", "exception", "algorithm",
        "recursion", "class", "loop", "array", "compile", "framework", "react", "node", "git", "regex",
        "database", "html", "css", "closure", "variable", "stack", "pointer", "script", "backend", "frontend",
        "docker", "linux", "json", "async", "thread", "complexity", "data structure",
    ],
    "Mathematics": [
        "math", "equation", "integral", "derivative", "calculus", "algebra", "geometry", "probability",
        "statistics", "matrix", "vector", "proof", "theorem", "solve for", "prime", "factorial", "logarithm",
        "trigonometry", "sum of", "percentage",
    ],
    "Science": [
        "physics", "chemistry", "biology", "atom", "molecule", "cell", "energy", "quantum", "evolution",
        "gravity", "planet", "climate", "dna", "enzyme", "reaction", "astronomy", "ecosystem", "science",
    ],
    "Technology": [
        "ai", "machine learning", "neural", "cloud", "network", "cybersecurity", "blockchain", "smartphone",
        "chip", "hardware", "operating system", "internet", "robot", "technology", "gadget", "software",
        "encryption", "llm",
    ],
    "Research & Current Events": [
        "latest", "news", "current", "today", "recent", "research", "study", "paper", "trend", "2025", "2026",
        "update", "release", "announced", "election", "price", "statistics on", "report",
    ],
    "Writing & Language": [
        "write", "essay", "email", "translate", "translation", "summarize", "summary", "rewrite", "grammar",
        "paraphrase", "story", "poem", "letter", "proofread", "tone", "caption", "blog",
    ],
    "Education & Study": [
        "study", "exam", "homework", "learn", "lesson", "course", "quiz", "revision", "curriculum", "teach",
        "student", "syllabus", "flashcard",
    ],
    "Business & Career": [
        "business", "startup", "marketing", "career", "resume", "interview", "salary", "finance", "invest",
        "budget", "product", "strategy", "management", "sales",
    ],
    "Creative Ideas": ["idea", "ideas", "brainstorm", "creative", "name for", "concept", "invent", "design"],
}


def classify_topic(text: str) -> str:
    lowered = (text or "").lower()
    scores: Counter = Counter()
    for topic, keywords in TOPICS.items():
        for kw in keywords:
            if " " in kw or not kw.isalnum():
                if kw in lowered:
                    scores[topic] += 2
            elif re.search(rf"\b{re.escape(kw)}\b", lowered):
                scores[topic] += 1
    if not scores:
        return "General"
    top, score = scores.most_common(1)[0]
    # Research & Current Events is a weak signal on its own; prefer a subject topic if tied.
    if top == "Research & Current Events":
        rest = [(t, s) for t, s in scores.most_common() if t != top]
        if rest and rest[0][1] >= score - 1:
            return rest[0][0]
    return top


# ---------------------------------------------------------------------------
# Weakness analysis (heuristic, explainable)
# ---------------------------------------------------------------------------
CODE_HINT = re.compile(
    r"\b(code|function|program|script|bug|error|exception|implement|python|javascript|typescript|java|c\+\+|rust|sql|regex|algorithm|class|api)\b",
    re.I,
)
FRESH_HINT = re.compile(r"\b(latest|current|currently|today|now|recent|newest|this year|2025|2026|price of|who is the)\b", re.I)
HEDGE_HINT = re.compile(r"(i'?m not sure|i cannot|i can't|i don't know|unable to|no ai service|demo mode)", re.I)


def identify_weaknesses(question: str, answer: str, *, research_used: bool, source_count: int) -> list[str]:
    weaknesses: list[str] = []
    a = answer or ""
    q = question or ""
    if len(q) > 40 and len(a) < 350:
        weaknesses.append("The answer is quite brief and may lack depth or a worked example.")
    if CODE_HINT.search(q) and "```" not in a:
        weaknesses.append("The question looks code-related but the answer contains no code example.")
    if len(a) > 1200 and not re.search(r"^(#{1,4} |\s*[-*] |\s*\d+\. )", a, re.M):
        weaknesses.append("The answer is long but has no headings or lists, so it may be hard to scan.")
    if FRESH_HINT.search(q) and (not research_used or source_count == 0):
        weaknesses.append("The question depends on current information, but the answer was not backed by sources.")
    if HEDGE_HINT.search(a):
        weaknesses.append("The answer hedges or declines, so it may not resolve the question.")
    q_terms = {t for t in tokenize(q) if "_" not in t}
    if len(q_terms) >= 3:
        a_terms = set(tokenize(a))
        overlap = len(q_terms & a_terms) / len(q_terms)
        if overlap < 0.3:
            weaknesses.append("The answer shares little vocabulary with the question, so it may be off-topic.")
    return weaknesses


# ---------------------------------------------------------------------------
# Guidance derived from user-selected reasons
# ---------------------------------------------------------------------------
IMPROVEMENT_REASONS = [
    "Incorrect information",
    "Explanation was unclear",
    "Not enough detail",
    "Missing code examples",
    "Did not answer my question",
    "Poor structure",
    "Other",
]

REASON_GUIDANCE = {
    "Incorrect information": "Double-check every factual claim. Prefer verified facts, state uncertainty explicitly, and suggest how to verify.",
    "Explanation was unclear": "Use plain language, define terms, and lead with an intuitive explanation and a concrete example before formal detail.",
    "Not enough detail": "Go deeper: cover the why as well as the what, include edge cases, and give a worked example.",
    "Missing code examples": "Include complete, runnable, commented code examples in fenced code blocks, plus a short explanation of the logic and complexity.",
    "Did not answer my question": "Answer the exact question in the first one or two sentences, then elaborate. Do not drift to adjacent topics.",
    "Poor structure": "Use headings, short paragraphs and numbered steps so the answer can be scanned quickly.",
    "Other": "Follow the user's free-text criticism closely.",
}


def clean_reasons(reasons) -> list[str]:
    out: list[str] = []
    for r in reasons or []:
        r = str(r).strip()
        if r in IMPROVEMENT_REASONS and r not in out:
            out.append(r)
    return out


# ---------------------------------------------------------------------------
# Retrieval
# ---------------------------------------------------------------------------
@dataclass
class Retrieved:
    positives: list[dict]
    corrections: list[dict]
    category_lessons: list[str]

    @property
    def total(self) -> int:
        return len(self.positives) + len(self.corrections)


def retrieve_examples(
    conn,
    question: str,
    category: str,
    *,
    threshold: float,
    k_positive: int = 3,
    k_correction: int = 2,
    exclude_message_ids: tuple[str, ...] = (),
) -> Retrieved:
    """Find saved answers and past mistakes relevant to ``question``."""
    best_rows = conn.execute("SELECT * FROM best_answers").fetchall()
    ranked = rank_by_similarity(question, [(r["id"], r["question"]) for r in best_rows])
    by_id = {r["id"]: r for r in best_rows}
    positives: list[dict] = []
    for ex_id, sim in ranked:
        row = by_id[ex_id]
        if sim < threshold or row["message_id"] in exclude_message_ids:
            continue
        # Highly rated examples win ties, but relevance stays the main signal.
        score = sim * (1 + 0.15 * math.tanh(row["quality_score"] - 1))
        positives.append(
            {
                "id": row["id"],
                "question": row["question"],
                "answer": row["answer"],
                "category": row["category"],
                "quality": row["quality_score"],
                "similarity": round(sim, 3),
                "score": score,
            }
        )
    positives.sort(key=lambda x: x["score"], reverse=True)
    positives = positives[:k_positive]

    corr_rows = conn.execute("SELECT * FROM corrections").fetchall()
    c_by_id = {r["id"]: r for r in corr_rows}
    c_ranked = rank_by_similarity(question, [(r["id"], r["question"]) for r in corr_rows])
    corrections: list[dict] = []
    for ex_id, sim in c_ranked:
        row = c_by_id[ex_id]
        if sim < threshold or row["message_id"] in exclude_message_ids:
            continue
        corrections.append(
            {
                "id": row["id"],
                "question": row["question"],
                "criticism": row["criticism"],
                "reasons": jloads(row["reasons"], []),
                "weaknesses": jloads(row["weaknesses"], []),
                "bad_answer_excerpt": (row["bad_answer"] or "")[:500],
                "improved_excerpt": (row["improved_answer"] or "")[:900],
                "category": row["category"],
                "similarity": round(sim, 3),
            }
        )
    corrections = corrections[:k_correction]

    # Recurring complaint patterns in this topic area, e.g. "Missing code examples" x3.
    pattern = Counter()
    for row in corr_rows:
        if row["category"] == category:
            pattern.update(jloads(row["reasons"], []))
    lessons = [REASON_GUIDANCE[r] for r, n in pattern.most_common() if n >= 2 and r in REASON_GUIDANCE][:3]
    return Retrieved(positives, corrections, lessons)


def record_retrieval(conn, message_id: str, retrieved: Retrieved) -> None:
    now = utcnow()
    for ex in retrieved.positives:
        conn.execute(
            "INSERT INTO retrieval_log(message_id, example_type, example_id, similarity, created_at) VALUES (?,?,?,?,?)",
            (message_id, "best_answer", ex["id"], ex["similarity"], now),
        )
        conn.execute("UPDATE best_answers SET times_used = times_used + 1 WHERE id = ?", (ex["id"],))
    for ex in retrieved.corrections:
        conn.execute(
            "INSERT INTO retrieval_log(message_id, example_type, example_id, similarity, created_at) VALUES (?,?,?,?,?)",
            (message_id, "correction", ex["id"], ex["similarity"], now),
        )
        conn.execute("UPDATE corrections SET times_used = times_used + 1 WHERE id = ?", (ex["id"],))


def short_context(conn, conversation_id: str, before_seq: int, limit: int = 3) -> str:
    """A compact recap of the turns before a message, stored with saved examples."""
    rows = conn.execute(
        "SELECT role, content FROM messages WHERE conversation_id = ? AND seq < ? AND status = 'complete' "
        "ORDER BY seq DESC LIMIT ?",
        (conversation_id, before_seq, limit * 2),
    ).fetchall()
    parts = [f"{r['role']}: {(r['content'] or '')[:240]}" for r in reversed(rows)]
    return "\n".join(parts)
