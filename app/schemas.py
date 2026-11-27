from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

ResearchMode = Literal["auto", "on", "off"]


def _clean(v: str) -> str:
    return v.replace("\x00", "").strip()


class ChatIn(BaseModel):
    conversation_id: str | None = Field(default=None, max_length=64)
    message: str = Field(min_length=1, max_length=12000)
    attachment_ids: list[str] = Field(default_factory=list, max_length=5)
    research: ResearchMode = "auto"

    _c = field_validator("message")(lambda cls, v: _clean(v))


class EditIn(BaseModel):
    content: str = Field(min_length=1, max_length=12000)
    research: ResearchMode = "auto"

    _c = field_validator("content")(lambda cls, v: _clean(v))


class RegenerateIn(BaseModel):
    research: ResearchMode = "auto"


class FeedbackIn(BaseModel):
    rating: Literal["good", "bad"]


class ImproveIn(BaseModel):
    reasons: list[str] = Field(default_factory=list, max_length=7)
    comment: str = Field(default="", max_length=2000)
    research: ResearchMode = "auto"


class ConversationCreate(BaseModel):
    title: str | None = Field(default=None, max_length=120)


class ConversationPatch(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    pinned: bool | None = None

    @field_validator("title")
    @classmethod
    def _t(cls, v):
        if v is None:
            return v
        v = _clean(v)
        if not v:
            raise ValueError("Title cannot be empty.")
        return v


class SettingsIn(BaseModel):
    display_name: str | None = Field(default=None, max_length=60)
    default_research: ResearchMode | None = None
    learning_enabled: bool | None = None
    custom_instructions: str | None = Field(default=None, max_length=1500)
