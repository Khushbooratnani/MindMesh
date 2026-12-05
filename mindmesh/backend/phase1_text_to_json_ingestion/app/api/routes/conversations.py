"""
Conversation API Routes — Cognitive Conversation Controller (CCC) REST Interface.
Implements:
  POST   /api/v1/conversations                       - Create new thread
  GET    /api/v1/conversations                       - List user threads
  GET    /api/v1/conversations/{thread_id}           - Get thread with history
  POST   /api/v1/conversations/{thread_id}/messages  - Send message (multi-turn step)
  DELETE /api/v1/conversations/{thread_id}           - Soft-delete thread

Backward-compatible: does NOT touch /api/v1/memories/search.
"""
import uuid
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.auth import get_current_user
from app.database.connection.session import get_db_session
from app.database.models.user import UserModel
from app.database.repositories.phase2_embedding_repo import Phase2EmbeddingRepository
from app.schemas.conversation_schemas import (
    ConversationMessageRequest,
    ConversationMessageResponse,
    ConversationThreadResponse,
    CreateConversationRequest,
)
from app.services.conversation_service import ConversationService
from app.services.memory_search_service import MemorySearchService

router = APIRouter(prefix="/api/v1/conversations", tags=["conversations"])


def _get_conversation_service(session: AsyncSession = Depends(get_db_session)) -> ConversationService:
    return ConversationService(
        session=session,
        search_service=MemorySearchService(embedding_repo=Phase2EmbeddingRepository(session)),
    )


@router.post("", response_model=ConversationThreadResponse, status_code=201)
async def create_conversation_thread(
    request: CreateConversationRequest,
    current_user: UserModel = Depends(get_current_user),
    svc: ConversationService = Depends(_get_conversation_service),
) -> ConversationThreadResponse:
    """Initialize a new conversational search thread.
    
    Optionally accepts an initial_message to start the first turn immediately.
    Returns the created thread with its generated ID.
    """
    thread_response, _ = await svc.create_thread(
        user_id=current_user.id,
        title=request.title or "New Conversation",
        initial_message=request.initial_message,
    )
    return thread_response


@router.get("", response_model=List[ConversationThreadResponse])
async def list_conversation_threads(
    limit: int = 30,
    offset: int = 0,
    current_user: UserModel = Depends(get_current_user),
    svc: ConversationService = Depends(_get_conversation_service),
) -> List[ConversationThreadResponse]:
    """List recent active conversation threads for the authenticated user."""
    return await svc.list_threads(user_id=current_user.id, limit=limit, offset=offset)


@router.get("/{thread_id}", response_model=ConversationThreadResponse)
async def get_conversation_thread(
    thread_id: str,
    current_user: UserModel = Depends(get_current_user),
    svc: ConversationService = Depends(_get_conversation_service),
) -> ConversationThreadResponse:
    """Fetch a conversation thread by ID including its full message history."""
    try:
        t_id = uuid.UUID(thread_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid thread_id format (must be UUID).")
    return await svc.get_thread(thread_id=t_id, user_id=current_user.id)


@router.post("/{thread_id}/messages", response_model=ConversationMessageResponse)
async def send_message(
    thread_id: str,
    request: ConversationMessageRequest,
    current_user: UserModel = Depends(get_current_user),
    svc: ConversationService = Depends(_get_conversation_service),
) -> ConversationMessageResponse:
    """Send a user message to an existing conversation thread.
    
    The backend evaluates the DST state machine:
    - If all required slots are present → executes search and returns results.
    - If a required slot is missing → returns a clarification question with quick-reply options.
    - After 3 clarification turns → forces search with available slots.
    
    Preserves full backward compatibility with POST /api/v1/memories/search.
    """
    try:
        t_id = uuid.UUID(thread_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid thread_id format (must be UUID).")

    return await svc.process_message(
        thread_id=t_id,
        user_id=current_user.id,
        message=request.message,
        latitude=request.latitude,
        longitude=request.longitude,
        group_id=request.group_id,
        radius_km=request.radius_km,
        location_query=request.location_query,
        mode=request.mode,
    )


@router.patch("/{thread_id}", response_model=ConversationThreadResponse)
async def rename_conversation_thread(
    thread_id: str,
    body: dict[str, Any],
    current_user: UserModel = Depends(get_current_user),
    svc: ConversationService = Depends(_get_conversation_service),
) -> ConversationThreadResponse:
    """Rename a conversation thread. Requires ownership by the requesting user."""
    try:
        t_id = uuid.UUID(thread_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid thread_id format (must be UUID).")
    title = str(body.get("title") or "").strip()
    if not title:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Title cannot be empty.")
    return await svc.rename_thread(thread_id=t_id, user_id=current_user.id, title=title[:120])


@router.delete("/{thread_id}", status_code=204)
async def delete_conversation_thread(
    thread_id: str,
    current_user: UserModel = Depends(get_current_user),
    svc: ConversationService = Depends(_get_conversation_service),
) -> None:
    """Soft-delete a conversation thread. Requires ownership by the requesting user."""
    try:
        t_id = uuid.UUID(thread_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid thread_id format (must be UUID).")
    await svc.delete_thread(thread_id=t_id, user_id=current_user.id)

