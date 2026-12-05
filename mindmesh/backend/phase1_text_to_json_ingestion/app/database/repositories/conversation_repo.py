import uuid
from typing import Any, List, Optional
from datetime import datetime, timezone
from sqlalchemy import select, update, delete
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models.conversations import ConversationThreadModel, ConversationTurnModel
from app.database.repositories.base import BaseRepository


class ConversationRepository(BaseRepository[ConversationThreadModel]):
    """Data access repository for conversation threads and turns."""

    async def create_thread(
        self,
        user_id: str,
        title: str = "New Conversation",
        initial_slots: Optional[dict[str, Any]] = None,
    ) -> ConversationThreadModel:
        """Create and persist a new conversation thread."""
        thread = ConversationThreadModel(
            id=uuid.uuid4(),
            user_id=user_id,
            title=title,
            state="ACTIVE",
            current_intent=None,
            slots=initial_slots or {},
            clarification_count=0,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        self.session.add(thread)
        await self.session.flush()
        return thread

    async def get_thread(
        self,
        thread_id: uuid.UUID | str,
        user_id: Optional[str] = None,
        include_turns: bool = False,
    ) -> Optional[ConversationThreadModel]:
        """Fetch a conversation thread by ID, optionally verifying ownership."""
        t_id = thread_id if isinstance(thread_id, uuid.UUID) else uuid.UUID(str(thread_id))
        stmt = select(ConversationThreadModel).where(ConversationThreadModel.id == t_id)
        if user_id:
            stmt = stmt.where(ConversationThreadModel.user_id == user_id)
        if include_turns:
            stmt = stmt.options(selectinload(ConversationThreadModel.turns))

        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def list_threads(
        self,
        user_id: str,
        limit: int = 30,
        offset: int = 0,
    ) -> List[ConversationThreadModel]:
        """Fetch recent active threads for a specific user."""
        stmt = (
            select(ConversationThreadModel)
            .where(
                ConversationThreadModel.user_id == user_id,
                ConversationThreadModel.state != "DELETED",
            )
            .order_by(ConversationThreadModel.updated_at.desc())
            .limit(limit)
            .offset(offset)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def update_thread(
        self,
        thread_id: uuid.UUID | str,
        slots: Optional[dict[str, Any]] = None,
        state: Optional[str] = None,
        title: Optional[str] = None,
        current_intent: Optional[str] = None,
        clarification_count: Optional[int] = None,
    ) -> Optional[ConversationThreadModel]:
        """Update mutable fields on an existing conversation thread."""
        t_id = thread_id if isinstance(thread_id, uuid.UUID) else uuid.UUID(str(thread_id))
        thread = await self.get_thread(t_id)
        if not thread:
            return None

        if slots is not None:
            thread.slots = slots
        if state is not None:
            thread.state = state
        if title is not None:
            thread.title = title
        if current_intent is not None:
            thread.current_intent = current_intent
        if clarification_count is not None:
            thread.clarification_count = clarification_count

        thread.updated_at = datetime.now(timezone.utc)
        await self.session.flush()
        return thread

    async def add_turn(
        self,
        thread_id: uuid.UUID | str,
        role: str,
        content: str,
        turn_type: str = "chat",
        rewritten_query: Optional[str] = None,
        retrieved_memory_ids: Optional[list[Any]] = None,
        search_metadata: Optional[dict[str, Any]] = None,
    ) -> ConversationTurnModel:
        """Append a message turn to a conversation thread."""
        t_id = thread_id if isinstance(thread_id, uuid.UUID) else uuid.UUID(str(thread_id))
        turn = ConversationTurnModel(
            id=uuid.uuid4(),
            thread_id=t_id,
            role=role,
            content=content,
            turn_type=turn_type,
            rewritten_query=rewritten_query,
            retrieved_memory_ids=retrieved_memory_ids or [],
            search_metadata=search_metadata or {},
            created_at=datetime.now(timezone.utc),
        )
        self.session.add(turn)
        await self.session.flush()
        return turn

    async def get_turns(
        self,
        thread_id: uuid.UUID | str,
        limit: int = 50,
    ) -> List[ConversationTurnModel]:
        """Fetch all turns for a thread ordered by creation timestamp ascending."""
        t_id = thread_id if isinstance(thread_id, uuid.UUID) else uuid.UUID(str(thread_id))
        stmt = (
            select(ConversationTurnModel)
            .where(ConversationTurnModel.thread_id == t_id)
            .order_by(ConversationTurnModel.created_at.asc())
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def delete_thread(
        self,
        thread_id: uuid.UUID | str,
        user_id: str,
    ) -> bool:
        """Mark a thread as deleted or remove it if owned by user."""
        t_id = thread_id if isinstance(thread_id, uuid.UUID) else uuid.UUID(str(thread_id))
        thread = await self.get_thread(t_id, user_id=user_id)
        if not thread:
            return False

        thread.state = "DELETED"
        thread.updated_at = datetime.now(timezone.utc)
        await self.session.flush()
        return True

    async def find_relevant_past_turns(
        self,
        user_id: str,
        exclude_thread_id: uuid.UUID | str,
        query_text: str,
        limit: int = 5,
    ) -> List[ConversationTurnModel]:
        """
        Cross-conversation long-term memory retrieval:
        Finds relevant user and assistant turns from PREVIOUS threads of the same user.
        Strictly enforces multi-user isolation (user_id match required).
        """
        if not query_text or not query_text.strip():
            return []

        ex_id = exclude_thread_id if isinstance(exclude_thread_id, uuid.UUID) else uuid.UUID(str(exclude_thread_id))

        # Extract non-trivial search tokens (length >= 3, skipping common noise words)
        stopwords = {
            "the", "and", "for", "with", "about", "this", "that", "what", "where",
            "when", "some", "any", "have", "from", "you", "your", "can", "could",
            "suggest", "recommend", "show", "find", "looking", "want", "need",
        }
        tokens = [
            t.lower() for t in query_text.strip().split()
            if len(t) >= 3 and t.lower() not in stopwords
        ]

        if not tokens:
            return []

        from sqlalchemy import or_
        conditions = [
            ConversationTurnModel.content.ilike(f"%{tok}%")
            for tok in tokens[:6]
        ]

        stmt = (
            select(ConversationTurnModel)
            .join(ConversationThreadModel, ConversationTurnModel.thread_id == ConversationThreadModel.id)
            .where(
                ConversationThreadModel.user_id == user_id,
                ConversationThreadModel.id != ex_id,
                ConversationThreadModel.state != "DELETED",
                or_(*conditions),
            )
            .order_by(ConversationTurnModel.created_at.desc())
            .limit(limit)
        )

        result = await self.session.execute(stmt)
        return list(result.scalars().all())

