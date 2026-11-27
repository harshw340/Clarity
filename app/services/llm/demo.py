"""Clearly labelled demo provider, used only when no AI service is configured.

It never pretends to answer the question. It explains that demo mode is active, how to
configure a real service, and shows what the surrounding pipeline (topic detection,
research decision, saved-answer retrieval) did, so the feedback system can still be
explored without credentials.
"""
from __future__ import annotations

import re
from typing import AsyncIterator

from .base import LLMProvider

DEMO_BANNER = "⚠️ **Demo mode — no AI service is configured.**"

HOW_TO = """To get real answers, set these variables in your `.env` file and restart Clarity:

```bash
LLM_PROVIDER=chat_completions   # or: messages
LLM_API_KEY=your-key-here
LLM_MODEL=your-model-name
# LLM_BASE_URL=https://your-provider.example/v1   # optional for hosted/local servers
```"""


class DemoProvider(LLMProvider):
    name = "demo"
    is_demo = True

    async def complete(self, messages, *, system="", max_tokens=None, temperature=None) -> str:
        # Planner / verifier calls cannot be answered in demo mode. Returning an empty
        # string makes callers fall back to their deterministic heuristics.
        return ""

    async def stream(self, messages, *, system="", max_tokens=None, temperature=None) -> AsyncIterator[str]:
        user = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
        question = _extract_question(user)
        shown = question if len(question) <= 160 else question[:157] + "…"
        examples = len(re.findall(r"<example\b", system))
        lessons = len(re.findall(r"<lesson\b", system))
        improving = "IMPROVEMENT REQUEST" in user

        parts = [DEMO_BANNER, ""]
        if improving:
            parts.append(
                "I can't rewrite the previous answer because no AI service is connected. "
                "Your criticism was saved, so it will be used as soon as a real service is configured."
            )
        else:
            parts.append(f"I can't answer *“{shown}”* yet, because there is no AI service behind me.")
        parts += [
            "",
            HOW_TO,
            "",
            "**What the pipeline did for this message**",
            f"- Saved best answers retrieved as references: **{examples}**",
            f"- Lessons from earlier corrections applied: **{lessons}**",
            "- Feedback buttons below are fully functional and stored in the database.",
        ]
        text = "\n".join(parts)
        for i in range(0, len(text), 24):
            yield text[i : i + 24]
        yield "\n<<<FOLLOWUPS>>>\n- How do I configure the AI service?\n- What does Research mode need?\n"


def _extract_question(user_content: str) -> str:
    m = re.search(r"<question>(.*?)</question>", user_content, re.S)
    text = m.group(1) if m else user_content
    text = re.sub(r"<attachment\b.*?</attachment>", "", text, flags=re.S)
    return text.strip().replace("\n", " ")
