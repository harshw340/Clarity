"""The answer-generation pipeline.

For every answer (new, regenerated, edited, or an improvement after criticism):

    classify topic -> retrieve saved examples & lessons -> decide on / run web research
    -> build prompt -> stream the model -> sanitise citations -> persist -> verify claims

The pipeline is an async generator of plain-dict events that the API layer sends to the
browser as server-sent events.
"""
from __future__ import annotations

import asyncio
import logging
from typing import AsyncIterator

from ..config import Settings
from ..db import Database, jdumps, new_id, utcnow
from .. import repo
from . import feedback as feedback_svc
from .learning import (
    Retrieved, REASON_GUIDANCE, classify_topic, identify_weaknesses, record_retrieval, retrieve_examples, similarity,
)
from .llm.base import LLMError, LLMProvider
from .prompts import (
    FOLLOWUP_MARKER, FollowupFilter, build_system_prompt, clean_followups, improvement_request, user_turn,
)
from .research.researcher import (
    format_sources_for_prompt, heuristic_needs_research, plan_research, run_research, sanitize_citations, verify_answer,
)
from .research.search import SearchProvider

log = logging.getLogger("clarity.chat")

NO_SEARCH_NOTE = (
    "This question appears to need current or externally verified information, but web search is not configured on this server, "
    "so no research was performed and nothing below has been checked against live sources."
)
EMPTY_SEARCH_NOTE = "A web search was attempted but returned no usable sources, so the answer is not backed by any retrieved source."


class ChatService:
    def __init__(self, settings: Settings, db: Database, llm: LLMProvider, search: SearchProvider | None):
        self.settings = settings
        self.db = db
        self.llm = llm
        self.search = search

    # ------------------------------------------------------------------
    async def generate(
        self,
        *,
        conversation_id: str,
        question_id: str,
        kind: str = "normal",
        parent_id: str | None = None,
        research_mode: str = "auto",
        improvement: dict | None = None,
    ) -> AsyncIterator[dict]:
        """Produce one assistant message. ``improvement`` carries reasons/comment/previous answer."""
        s = self.settings
        with self.db.session() as conn:
            q = conn.execute("SELECT * FROM messages WHERE id = ?", (question_id,)).fetchone()
            question_text = q["content"]
            topic = classify_topic(question_text)
            msg_id = new_id()
            conn.execute(
                """INSERT INTO messages(id, conversation_id, role, kind, parent_id, question_id, content, status, topic,
                       research_mode, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (msg_id, conversation_id, "assistant", kind, parent_id, question_id, "", "streaming", topic, research_mode, utcnow()),
            )
            conn.execute("UPDATE messages SET topic = ? WHERE id = ?", (topic, question_id))
            learning_on = repo.get_setting(conn, "learning_enabled", "1") == "1"
            custom = repo.get_setting(conn, "custom_instructions", "")
            history = repo.build_history(conn, conversation_id, q["seq"])
            attachments = repo.get_attachments_for(conn, question_id)
            conv_title_hint = ""
            if history:
                conv_title_hint = "\n".join(f"{m['role']}: {m['content'][:200]}" for m in history[-4:])

        yield {"type": "meta", "message_id": msg_id, "question_id": question_id, "kind": kind, "parent_id": parent_id, "topic": topic}

        visible = ""
        finished = False
        sources: list = []
        research_note = ""
        research_used = False
        retrieved = Retrieved([], [], [])
        try:
            # 1. Learned examples --------------------------------------------------------
            if learning_on:
                exclude = (parent_id,) if parent_id else ()
                with self.db.session() as conn:
                    retrieved = retrieve_examples(
                        conn, question_text, topic, threshold=s.similarity_threshold, exclude_message_ids=exclude
                    )
                    record_retrieval(conn, msg_id, retrieved)
                    conn.execute("UPDATE messages SET examples_used = ? WHERE id = ?", (retrieved.total, msg_id))
                if retrieved.total or retrieved.category_lessons:
                    yield {
                        "type": "learning",
                        "saved_answers": [{"id": e["id"], "question": e["question"], "similarity": e["similarity"]} for e in retrieved.positives],
                        "corrections": [{"id": e["id"], "question": e["question"], "similarity": e["similarity"]} for e in retrieved.corrections],
                        "lessons": len(retrieved.category_lessons),
                    }

            # 2. Research decision -----------------------------------------------------
            do_research, queries = False, [question_text[:200]]
            hint = conv_title_hint
            if improvement and improvement.get("comment"):
                hint += f"\nThe user said the previous answer was wrong: {improvement['comment'][:300]}"
            if research_mode != "off":
                if self.search is None:
                    wants = research_mode == "on" or heuristic_needs_research(question_text)
                    if wants:
                        research_note = NO_SEARCH_NOTE
                        yield {"type": "notice", "level": "warning", "message": "Web research isn't configured, so this answer is not backed by live sources."}
                else:
                    if research_mode == "on":
                        do_research = True
                        if not self.llm.is_demo:
                            plan = await plan_research(self.llm, question_text, hint)
                            queries = plan["queries"]
                    else:
                        yield {"type": "status", "phase": "planning", "message": "Deciding whether research is needed…"}
                        plan = await plan_research(self.llm, question_text, hint)
                        do_research, queries = plan["needs_research"], plan["queries"]

            if do_research and self.search is not None:
                research_used = True
                yield {"type": "research", "state": "start", "queries": queries}
                status_events: list[dict] = []

                async def on_status(phase: str, message: str) -> None:
                    status_events.append({"type": "status", "phase": phase, "message": message})

                task = asyncio.create_task(run_research(queries=queries, provider=self.search, settings=s, on_status=on_status))
                while not task.done():
                    await asyncio.sleep(0.05)
                    while status_events:
                        yield status_events.pop(0)
                while status_events:
                    yield status_events.pop(0)
                result = task.result()
                sources = result.sources
                if sources:
                    with self.db.session() as conn:
                        for src in sources:
                            conn.execute(
                                """INSERT INTO sources(message_id, idx, title, url, domain, snippet, published, reliability,
                                       reliability_score, fetched, retrieved_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                                (msg_id, src.idx, src.title, src.url, src.domain, src.snippet, src.published, src.reliability,
                                 src.reliability_score, int(src.fetched), utcnow()),
                            )
                    yield {
                        "type": "sources",
                        "sources": [
                            {"idx": x.idx, "title": x.title, "url": x.url, "domain": x.domain, "snippet": x.snippet,
                             "published": x.published, "reliability": x.reliability, "fetched": x.fetched}
                            for x in sources
                        ],
                    }
                else:
                    research_used = False
                    research_note = EMPTY_SEARCH_NOTE + (" " + " ".join(result.errors) if result.errors else "")
                    yield {"type": "notice", "level": "warning", "message": research_note}

            # 3. Prompt ------------------------------------------------------------------
            system = build_system_prompt(
                custom_instructions=custom,
                sources_block=format_sources_for_prompt(sources) if sources else "",
                research_note=research_note,
                examples=retrieved.positives,
                corrections=retrieved.corrections,
                category_lessons=retrieved.category_lessons,
            )
            guidance: list[str] = []
            previous = ""
            if improvement:
                previous = improvement["previous_answer"]
                guidance = [REASON_GUIDANCE[r] for r in improvement.get("reasons", []) if r in REASON_GUIDANCE]

            def final_turn(stronger: bool = False) -> dict:
                if improvement:
                    return {"role": "user", "content": improvement_request(
                        question=question_text, previous_answer=previous, reasons=improvement.get("reasons", []),
                        comment=improvement.get("comment", ""), weaknesses=improvement.get("weaknesses", []),
                        guidance=guidance, attachments=attachments, stronger=stronger)}
                return {"role": "user", "content": user_turn(question_text, attachments, wrap=True)}

            yield {"type": "status", "phase": "writing", "message": "Writing the answer…"}

            # 4. Stream ------------------------------------------------------------------
            followups_raw = ""
            for attempt in range(2):
                filt = FollowupFilter(FOLLOWUP_MARKER)
                messages = history + [final_turn(stronger=attempt == 1)]
                async for piece in self.llm.stream(messages, system=system, temperature=(0.7 if attempt else None)):
                    out = filt.feed(piece)
                    if out:
                        visible += out
                        yield {"type": "token", "text": out}
                tail = filt.finish()
                if tail:
                    visible += tail
                    yield {"type": "token", "text": tail}
                followups_raw = filt.hidden
                # Never show the user an (almost) identical copy of the answer they just rejected.
                if improvement and attempt == 0 and not self.llm.is_demo and visible.strip() and similarity(visible, previous) > 0.92:
                    visible = ""
                    yield {"type": "reset"}
                    continue
                break

            answer = visible.strip()
            if not answer:
                raise LLMError("The AI service returned an empty response. Please try again.", code="empty_response")
            answer = sanitize_citations(answer, len(sources))
            followups = clean_followups(followups_raw)

            # 5. Persist -----------------------------------------------------------------
            with self.db.session() as conn:
                conn.execute(
                    """UPDATE messages SET content=?, status='complete', followups=?, research_used=?, research_note=?, error=NULL
                       WHERE id=?""",
                    (answer, jdumps(followups), int(research_used), research_note or None, msg_id),
                )
                conn.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (utcnow(), conversation_id))
                if improvement and parent_id:
                    feedback_svc.link_improvement(conn, parent_id, msg_id, answer)
                message = repo.get_message(conn, msg_id)
            finished = True
            yield {"type": "done", "message": message}

            # 6. Claim cross-check (after the answer is already usable) ---------------------
            if research_used and len(sources) >= 2 and not self.llm.is_demo:
                yield {"type": "status", "phase": "verifying", "message": "Cross-checking key claims against the sources…"}
                verification = await verify_answer(self.llm, answer, sources)
                if verification:
                    with self.db.session() as conn:
                        conn.execute("UPDATE messages SET verification = ? WHERE id = ?", (jdumps(verification), msg_id))
                    yield {"type": "verification", "verification": verification}
        except LLMError as exc:
            finished = True
            yield await self._fail(msg_id, visible, exc.user_message, exc.code)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - last line of defence, details go to the log only
            log.exception("Unexpected failure while generating an answer")
            finished = True
            yield await self._fail(msg_id, visible, "Something went wrong while generating the answer. Please try again.", "internal_error")
        finally:
            if not finished:
                # Client disconnected or pressed Stop: keep what was produced so far.
                with self.db.session() as conn:
                    conn.execute(
                        "UPDATE messages SET content = ?, status = 'stopped' WHERE id = ? AND status = 'streaming'",
                        (visible.strip(), msg_id),
                    )

    async def _fail(self, msg_id: str, partial: str, user_message: str, code: str) -> dict:
        with self.db.session() as conn:
            conn.execute(
                "UPDATE messages SET content = ?, status = 'error', error = ? WHERE id = ?",
                (partial.strip(), user_message, msg_id),
            )
            message = repo.get_message(conn, msg_id)
        return {"type": "error", "code": code, "message": user_message, "message_obj": message}
