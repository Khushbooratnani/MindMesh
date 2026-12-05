"""Conversation Service — MindSeek Intelligent Conversational Controller."""
import asyncio
import logging
import uuid
from typing import Any, List, Optional

from fastapi import HTTPException, status
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models.phase1_output import Phase1OutputModel
from app.database.repositories.conversation_repo import ConversationRepository
from app.database.repositories.phase2_embedding_repo import Phase2EmbeddingRepository
from app.schemas.conversation_schemas import (
    ConversationMessageResponse,
    ConversationThreadResponse,
    ConversationTurnResponse,
)
from app.schemas.search_schemas import MemorySearchResult
from app.services.authz_service import AuthorizationService
from app.services.memory_search_service import MemorySearchService
from app.services.mindseek_intelligence import (
    classify_query,
    conversational_reply,
    grounded_answer,
    search_result_to_candidate,
)

logger = logging.getLogger(__name__)


class ConversationService:
    """Manages conversational state, intent routing, and strictly grounded retrieval."""

    def __init__(
        self,
        session: AsyncSession,
        search_service: Optional[MemorySearchService] = None,
        conversation_repo: Optional[ConversationRepository] = None,
    ):
        self.session = session
        self.repo = conversation_repo or ConversationRepository(session)
        self.search_service = search_service or MemorySearchService(
            embedding_repo=Phase2EmbeddingRepository(session)
        )

    async def create_thread(
        self,
        user_id: str,
        title: str = "New Conversation",
        initial_message: Optional[str] = None,
        latitude: Optional[float] = None,
        longitude: Optional[float] = None,
        group_id: Optional[Any] = None,
    ) -> tuple[ConversationThreadResponse, Optional[ConversationMessageResponse]]:
        thread = await self.repo.create_thread(
            user_id=user_id,
            title=title or "New Conversation",
            initial_slots={},
        )
        await self.session.commit()

        initial_msg_resp = None
        if initial_message:
            initial_msg_resp = await self.process_message(
                thread_id=thread.id,
                user_id=user_id,
                message=initial_message,
                latitude=latitude,
                longitude=longitude,
                group_id=group_id,
            )

        refreshed = await self.repo.get_thread(thread.id, user_id=user_id, include_turns=True)
        return self._format_thread_response(refreshed), initial_msg_resp

    async def get_thread(self, thread_id: uuid.UUID | str, user_id: str) -> ConversationThreadResponse:
        t_id = thread_id if isinstance(thread_id, uuid.UUID) else uuid.UUID(str(thread_id))
        thread = await self.repo.get_thread(t_id, user_id=user_id, include_turns=True)
        if not thread or thread.state == "DELETED":
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Conversation thread not found or access denied.",
            )
        return self._format_thread_response(thread)

    async def list_threads(
        self,
        user_id: str,
        limit: int = 30,
        offset: int = 0,
    ) -> List[ConversationThreadResponse]:
        threads = await self.repo.list_threads(user_id=user_id, limit=limit, offset=offset)
        return [self._format_thread_response(t) for t in threads]

    async def rename_thread(self, thread_id: uuid.UUID | str, user_id: str, title: str) -> ConversationThreadResponse:
        t_id = thread_id if isinstance(thread_id, uuid.UUID) else uuid.UUID(str(thread_id))
        thread = await self.repo.get_thread(t_id, user_id=user_id, include_turns=False)
        if not thread:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Conversation thread not found or access denied.",
            )
        thread.title = title[:120]
        await self.session.commit()
        return await self.get_thread(t_id, user_id=user_id)

    async def delete_thread(self, thread_id: uuid.UUID | str, user_id: str) -> bool:
        t_id = thread_id if isinstance(thread_id, uuid.UUID) else uuid.UUID(str(thread_id))
        success = await self.repo.delete_thread(t_id, user_id=user_id)
        if not success:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Conversation thread not found or access denied.",
            )
        await self.session.commit()
        return True

    async def _validate_supporting_ids(
        self,
        user_id: str,
        candidate_ids: list[str],
        candidate_map: dict[str, MemorySearchResult],
    ) -> list[str]:
        """Server-side validation gate: verify non-deleted, authorized, and deduplicated."""
        deduped = [mid for mid in dict.fromkeys(candidate_ids) if mid in candidate_map]
        if not deduped:
            return []

        active_rows = (
            await self.session.execute(
                select(Phase1OutputModel.memory_id).where(
                    and_(
                        Phase1OutputModel.memory_id.in_(deduped),
                        Phase1OutputModel.is_deleted == False,
                        Phase1OutputModel.privacy != "PRIVATE_LOCKER",
                    )
                )
            )
        ).scalars().all()
        active_set = {str(m) for m in active_rows}

        verified: list[str] = []
        for mid in deduped:
            if mid not in active_set:
                continue
            if await AuthorizationService.can_read_memory(self.session, user_id, mid, False):
                verified.append(mid)
        return verified

    async def process_message(
        self,
        thread_id: uuid.UUID | str,
        user_id: str,
        message: str,
        latitude: Optional[float] = None,
        longitude: Optional[float] = None,
        group_id: Optional[Any] = None,
        radius_km: Optional[float] = None,
        location_query: Optional[str] = None,
        mode: Optional[str] = "hybrid",
    ) -> ConversationMessageResponse:
        t_id = thread_id if isinstance(thread_id, uuid.UUID) else uuid.UUID(str(thread_id))
        thread = await self.repo.get_thread(t_id, user_id=user_id)
        if not thread or thread.state == "DELETED":
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Conversation thread not found or access denied.",
            )

        prior_turns = await self.repo.get_turns(t_id, limit=30)
        history = [{"role": t.role, "content": t.content} for t in prior_turns]

        await self.repo.add_turn(
            thread_id=t_id,
            role="user",
            content=message,
            turn_type="chat",
        )

        new_title = None
        if thread.title in ("New Conversation", "MindSeek Search") and len(prior_turns) == 0:
            clean_first = message.strip()
            new_title = (clean_first[:35] + "...") if len(clean_first) > 35 else clean_first

        is_spatial_request = (radius_km is not None and radius_km > 0) or bool(location_query) or (mode == "nearby")
        prior_was_clarification = bool(prior_turns and prior_turns[-1].turn_type == "clarification")
        force_search = message.strip().lower() in ("search now", "just search", "show results") or is_spatial_request

        # Release DB transaction before calling Qwen
        await self.session.commit()

        analysis = await asyncio.to_thread(classify_query, message, history)
        intent = analysis.get("intent", "factual_question")
        sentiment = analysis.get("sentiment", "neutral")
        requires_retrieval = bool(analysis.get("requires_retrieval", True)) or force_search
        needs_clar = bool(analysis.get("needs_clarification", False)) and not force_search and not prior_was_clarification

        # 1. Conversational / Non-Retrieval Path (0 DB vector queries, 0 supporting memories)
        if not requires_retrieval:
            reply = await asyncio.to_thread(conversational_reply, message, history, analysis)
            await self.repo.update_thread(
                thread_id=t_id,
                current_intent=intent,
                title=new_title,
            )
            await self.repo.add_turn(
                thread_id=t_id,
                role="assistant",
                content=reply,
                turn_type="chat",
                retrieved_memory_ids=[],
                search_metadata={
                    "intent": intent,
                    "response_type": "conversational",
                    "sentiment": sentiment,
                    "grounded": False,
                    "supporting_memory_ids": [],
                },
            )
            await self.session.commit()
            return ConversationMessageResponse(
                thread_id=str(t_id),
                turn_type="chat",
                response_type="conversational",
                intent=intent,
                sentiment=sentiment,
                grounded=False,
                needs_clarification=False,
                assistant_message=reply,
                active_slots=thread.slots or {},
                suggested_options=[],
                rewritten_query=None,
                results=[],
                supporting_memory_ids=[],
            )

        # 2. Ambiguous Clarification Path (capped at 2 clarification turns)
        if needs_clar and thread.clarification_count < 2 and analysis.get("clarification_question"):
            clar_text = str(analysis["clarification_question"]).strip()
            await self.repo.update_thread(
                thread_id=t_id,
                current_intent=intent,
                clarification_count=thread.clarification_count + 1,
                title=new_title,
            )
            await self.repo.add_turn(
                thread_id=t_id,
                role="assistant",
                content=clar_text,
                turn_type="clarification",
                search_metadata={
                    "intent": intent,
                    "response_type": "clarification",
                    "sentiment": sentiment,
                    "grounded": False,
                    "supporting_memory_ids": [],
                },
            )
            await self.session.commit()
            return ConversationMessageResponse(
                thread_id=str(t_id),
                turn_type="clarification",
                response_type="clarification",
                intent=intent,
                sentiment=sentiment,
                grounded=False,
                needs_clarification=True,
                assistant_message=clar_text,
                active_slots=thread.slots or {},
                suggested_options=["Search now"],
                rewritten_query=None,
                results=[],
                supporting_memory_ids=[],
            )

        # 3. Authorized Candidate Retrieval (skip intermediate LLM answer; handle grounding below)
        rewritten_query = (analysis.get("rewritten_query") or "").strip() or message
        if prior_was_clarification and len(history) >= 2:
            # Blend original ambiguous prompt with clarification answer if rewritten_query omitted it
            if len(rewritten_query.split()) <= 3:
                rewritten_query = f"{history[-2]['content']} ({message})".strip()

        search_resp = await self.search_service.search(
            session=self.session,
            query=rewritten_query,
            top_k=10,
            user_id=user_id,
            group_id=group_id,
            location_query=location_query,
            latitude=latitude,
            longitude=longitude,
            radius_km=radius_km,
            mode=mode or "hybrid",
            generate_answer=False,
            skip_answer=True,
        )

        candidates: list[MemorySearchResult] = list(search_resp.results or [])

        # Supplement with recent authorized memories for broad intents or low vector recall
        if not is_spatial_request and (
            intent in ("summarization", "temporal_question", "media_request")
            or len(candidates) < 4
        ):
            target_gid = None
            if group_id:
                try:
                    target_gid = group_id if isinstance(group_id, uuid.UUID) else uuid.UUID(str(group_id))
                except Exception:
                    target_gid = None
            ql = rewritten_query.lower()
            media_filter = None
            if any(w in ql for w in ("photo", "image", "picture", "pic", "snapshot")):
                media_filter = "image"
            elif any(w in ql for w in ("audio", "voice", "recording", "memo", "spoken")):
                media_filter = "audio"

            recent_raw = await self.search_service.fetch_recent_authorized_candidates(
                session=self.session,
                user_id=user_id,
                group_id=target_gid,
                limit=8,
                media_type_filter=media_filter,
            )
            recent_formatted = await self.search_service._build_formatted_results(
                self.session, user_id, recent_raw
            )
            seen = {c.memory_id for c in candidates}
            for rf in recent_formatted:
                if rf.memory_id not in seen:
                    candidates.append(rf)
                    seen.add(rf.memory_id)

        candidates = candidates[:10]
        candidate_map = {c.memory_id: c for c in candidates}

        if not candidates:
            no_ev_msg = (
                f'I couldn\'t find any saved memories confirming "{message}".'
            )
            await self.repo.update_thread(thread_id=t_id, current_intent=intent, title=new_title)
            await self.repo.add_turn(
                thread_id=t_id,
                role="assistant",
                content=no_ev_msg,
                turn_type="search_result",
                rewritten_query=rewritten_query,
                retrieved_memory_ids=[],
                search_metadata={
                    "intent": intent,
                    "response_type": "insufficient_evidence",
                    "sentiment": sentiment,
                    "grounded": False,
                    "supporting_memory_ids": [],
                },
            )
            await self.session.commit()
            return ConversationMessageResponse(
                thread_id=str(t_id),
                turn_type="search_result",
                response_type="insufficient_evidence",
                intent=intent,
                sentiment=sentiment,
                grounded=False,
                needs_clarification=False,
                assistant_message=no_ev_msg,
                active_slots=thread.slots or {},
                suggested_options=[],
                rewritten_query=rewritten_query,
                results=[],
                supporting_memory_ids=[],
            )

        # Release transaction before Qwen grounded generation
        await self.session.commit()
        llm_cands = [search_result_to_candidate(c) for c in candidates]
        ga = await asyncio.to_thread(
            grounded_answer,
            message=message,
            rewritten_query=rewritten_query,
            history=history,
            candidates=llm_cands,
        )

        if ga.get("llm_failed"):
            # Resilient fallback if LLM fails
            fallback_ans = await asyncio.to_thread(
                self.search_service.llm_service.answer_from_memories,
                query=rewritten_query,
                memories=[c.memory for c in candidates[:5]],
            )
            valid_ids = await self._validate_supporting_ids(
                user_id, [c.memory_id for c in candidates[:5]], candidate_map
            )
            final_results = [candidate_map[mid] for mid in valid_ids]
            resp_type = "grounded" if final_results else "insufficient_evidence"
            assistant_text = fallback_ans
            is_grounded = bool(final_results)
        elif ga.get("needs_clarification") and ga.get("clarification_question") and thread.clarification_count < 2:
            clar_text = str(ga["clarification_question"]).strip()
            await self.repo.update_thread(
                thread_id=t_id,
                current_intent=intent,
                clarification_count=thread.clarification_count + 1,
                title=new_title,
            )
            await self.repo.add_turn(
                thread_id=t_id,
                role="assistant",
                content=clar_text,
                turn_type="clarification",
                rewritten_query=rewritten_query,
                search_metadata={
                    "intent": intent,
                    "response_type": "clarification",
                    "grounded": False,
                    "supporting_memory_ids": [],
                },
            )
            await self.session.commit()
            return ConversationMessageResponse(
                thread_id=str(t_id),
                turn_type="clarification",
                response_type="clarification",
                intent=intent,
                sentiment=sentiment,
                grounded=False,
                needs_clarification=True,
                assistant_message=clar_text,
                active_slots=thread.slots or {},
                suggested_options=["Search now"],
                rewritten_query=rewritten_query,
                results=[],
                supporting_memory_ids=[],
            )
        else:
            valid_ids = await self._validate_supporting_ids(
                user_id, ga.get("used_memory_ids") or [], candidate_map
            )
            is_grounded = bool(ga.get("grounded")) and not ga.get("insufficient_evidence") and bool(valid_ids)
            if not is_grounded:
                valid_ids = []
            final_results = [candidate_map[mid] for mid in valid_ids]
            resp_type = "grounded" if is_grounded else "insufficient_evidence"
            assistant_text = ga.get("answer") or f'I couldn\'t find any saved memories confirming "{message}".'

        await self.repo.update_thread(
            thread_id=t_id,
            current_intent=intent,
            clarification_count=0 if is_grounded else thread.clarification_count,
            title=new_title,
        )
        await self.repo.add_turn(
            thread_id=t_id,
            role="assistant",
            content=assistant_text,
            turn_type="search_result",
            rewritten_query=rewritten_query,
            retrieved_memory_ids=valid_ids,
            search_metadata={
                "intent": intent,
                "response_type": resp_type,
                "sentiment": sentiment,
                "grounded": is_grounded,
                "total_results": len(final_results),
                "supporting_memory_ids": valid_ids,
            },
        )
        await self.session.commit()

        return ConversationMessageResponse(
            thread_id=str(t_id),
            turn_type="search_result",
            response_type=resp_type,
            intent=intent,
            sentiment=sentiment,
            grounded=is_grounded,
            needs_clarification=False,
            assistant_message=assistant_text,
            active_slots=thread.slots or {},
            suggested_options=[],
            rewritten_query=rewritten_query,
            results=final_results,
            supporting_memory_ids=valid_ids,
        )

    def _format_thread_response(self, thread: Any) -> ConversationThreadResponse:
        turns_resp = []
        if hasattr(thread, "turns") and thread.turns:
            for t in thread.turns:
                meta = t.search_metadata or {}
                turns_resp.append(
                    ConversationTurnResponse(
                        id=str(t.id),
                        role=t.role,
                        content=t.content,
                        turn_type=t.turn_type,
                        created_at=t.created_at.isoformat() if t.created_at else "",
                        rewritten_query=t.rewritten_query,
                        retrieved_memory_ids=t.retrieved_memory_ids or [],
                        supporting_memory_ids=meta.get("supporting_memory_ids", []),
                        search_metadata=meta,
                    )
                )

        return ConversationThreadResponse(
            id=str(thread.id),
            title=thread.title,
            state=thread.state,
            slots=thread.slots or {},
            clarification_count=thread.clarification_count,
            created_at=thread.created_at.isoformat() if thread.created_at else "",
            updated_at=thread.updated_at.isoformat() if thread.updated_at else "",
            turns=turns_resp,
        )
