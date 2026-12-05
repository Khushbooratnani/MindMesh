from typing import Any, List, Optional
from pydantic import BaseModel, ConfigDict, Field

from app.schemas.search_schemas import MemorySearchResult


class CreateConversationRequest(BaseModel):
    """Request to initialize a new conversation thread."""
    model_config = ConfigDict(extra="ignore")

    title: Optional[str] = Field(default="New Conversation", description="Optional title for the thread")
    initial_message: Optional[str] = Field(default=None, description="Optional opening user query")


class ConversationMessageRequest(BaseModel):
    """User message turn sent into an existing conversation thread."""
    model_config = ConfigDict(extra="ignore")

    message: str = Field(..., min_length=1, description="User message text")
    latitude: Optional[float] = Field(default=None, description="Client device latitude if available")
    longitude: Optional[float] = Field(default=None, description="Client device longitude if available")
    group_id: Optional[Any] = Field(default=None, description="Optional group context filter")
    radius_km: Optional[float] = Field(default=None, ge=0.1, le=200.0)
    location_query: Optional[str] = Field(default=None)
    mode: Optional[str] = Field(default="hybrid")


class ConversationTurnResponse(BaseModel):
    """Single turn representation in thread history."""
    model_config = ConfigDict(extra="ignore")

    id: str
    role: str
    content: str
    turn_type: str
    created_at: str
    rewritten_query: Optional[str] = None
    retrieved_memory_ids: list[str] = Field(default_factory=list)
    supporting_memory_ids: list[str] = Field(default_factory=list, description="Validated IDs of memories that provide factual evidence for the grounded answer")
    search_metadata: dict[str, Any] = Field(default_factory=dict)


class ConversationThreadResponse(BaseModel):
    """Complete conversation thread details including message history."""
    model_config = ConfigDict(extra="ignore")

    id: str
    title: str
    state: str
    slots: dict[str, Any] = Field(default_factory=dict)
    clarification_count: int = 0
    created_at: str
    updated_at: str
    turns: list[ConversationTurnResponse] = Field(default_factory=list)


class ConversationMessageResponse(BaseModel):
    """Response returned after processing a user message turn."""
    model_config = ConfigDict(extra="ignore")

    thread_id: str
    turn_type: str = Field(..., description="'clarification' | 'search_result' | 'chat'")
    response_type: Optional[str] = Field(default=None, description="'conversational' | 'grounded' | 'insufficient_evidence' | 'clarification'")
    intent: Optional[str] = None
    sentiment: Optional[str] = None
    grounded: bool = False
    needs_clarification: bool = False
    assistant_message: str
    active_slots: dict[str, Any] = Field(default_factory=dict)
    suggested_options: list[str] = Field(default_factory=list, description="Suggested quick-reply options if clarifying")
    rewritten_query: Optional[str] = Field(default=None, description="Synthesized standalone search query when search executed")
    results: list[MemorySearchResult] = Field(default_factory=list, description="Retrieved memories when search executed")
    supporting_memory_ids: list[str] = Field(default_factory=list, description="Validated IDs of memories that provide factual evidence for the grounded answer")

