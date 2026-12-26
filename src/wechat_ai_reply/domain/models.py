from __future__ import annotations
import hashlib, uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()

def new_id() -> str:
    return uuid.uuid4().hex

@dataclass
class Session:
    id: str
    name: str
    session_type: str = "private"  # private | group
    authorized: bool = False
    auto_generate: bool = False
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)

@dataclass
class Message:
    session_id: str
    sender: str
    content: str
    message_type: str = "text"
    direction: str = "incoming"  # incoming | outgoing
    timestamp: str = field(default_factory=now_iso)
    id: str = field(default_factory=new_id)
    external_id: str | None = None

    @property
    def fingerprint(self) -> str:
        """Stable dedup fingerprint. Limitation: identical text from same sender
        in same second-bucket collides; external_id preferred when available."""
        if self.external_id:
            raw = f"ext|{self.session_id}|{self.external_id}"
        else:
            bucket = self.timestamp[:19]  # second precision
            raw = f"{self.session_id}|{self.sender}|{self.direction}|{bucket}|{self.content}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

@dataclass
class ReplySuggestion:
    session_id: str
    trigger_message_id: str
    generation_id: str
    style: str
    original_text: str
    edited_text: str | None = None
    id: str = field(default_factory=new_id)
    created_at: str = field(default_factory=now_iso)
    @property
    def display_text(self) -> str:
        return self.edited_text if self.edited_text is not None else self.original_text

@dataclass
class GenerationTask:
    session_id: str
    trigger_message_id: str
    status: str = "pending"  # pending|running|completed|failed|stale
    id: str = field(default_factory=new_id)
    generation_id: str = field(default_factory=new_id)
    created_at: str = field(default_factory=now_iso)
    completed_at: str | None = None
    error_message: str | None = None

@dataclass
class UserPreference:
    language: str = "zh-CN"
    length: str = "medium"       # short|medium|long
    style: str = "自然日常"
    humor: int = 1               # 0..3
    emoji: int = 0               # 0..3
    ask_questions: bool = False
    avoid_time_commitments: bool = True
    avoid_overenthusiasm: bool = True
    avoid_formality: bool = True
    def to_dict(self): return self.__dict__.copy()
    @classmethod
    def from_dict(cls, d): return cls(**{k: v for k, v in (d or {}).items() if k in cls.__dataclass_fields__})

@dataclass
class ReplyRequest:
    session_id: str
    trigger_message_id: str
    generation_id: str
    conversation_type: str
    recent_messages: list
    user_preferences: dict
    custom_instruction: str | None = None

STYLES = [("natural", "自然日常"), ("polite", "稳妥得体"), ("concise", "简洁直接")]
