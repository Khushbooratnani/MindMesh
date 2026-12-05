import uuid
from datetime import datetime, timezone
from typing import Any, List, Optional

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import JSON

from app.database.models.base import Base, GUID, TimestampMixin


class ConversationThreadModel(Base, TimestampMixin):
    """Stores persistent conversational search threads and accumulated slot states."""
    __tablename__ = "conversation_threads"

    id: Mapped[uuid.UUID] = mapped_column(
        GUID,
        primary_key=True,
        default=uuid.uuid4,
    )
    user_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(
        String(256),
        nullable=False,
        default="New Conversation",
    )
    state: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="ACTIVE",
    )
    current_intent: Mapped[Optional[str]] = mapped_column(
        String(64),
        nullable=True,
    )
    slots: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=dict,
    )
    clarification_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )

    turns: Mapped[List["ConversationTurnModel"]] = relationship(
        "ConversationTurnModel",
        back_populates="thread",
        cascade="all, delete-orphan",
        order_by="ConversationTurnModel.created_at.asc()",
    )


class ConversationTurnModel(Base):
    """Stores individual message turns within a conversation thread."""
    __tablename__ = "conversation_turns"

    id: Mapped[uuid.UUID] = mapped_column(
        GUID,
        primary_key=True,
        default=uuid.uuid4,
    )
    thread_id: Mapped[uuid.UUID] = mapped_column(
        GUID,
        ForeignKey("conversation_threads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role: Mapped[str] = mapped_column(
        String(16),
        nullable=False,  # user, assistant, system
    )
    content: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )
    turn_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="chat",  # chat, clarification, search_result
    )
    rewritten_query: Mapped[Optional[str]] = mapped_column(
        Text,
        nullable=True,
    )
    retrieved_memory_ids: Mapped[list[Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=list,
    )
    search_metadata: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=dict,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    thread: Mapped["ConversationThreadModel"] = relationship(
        "ConversationThreadModel",
        back_populates="turns",
    )

