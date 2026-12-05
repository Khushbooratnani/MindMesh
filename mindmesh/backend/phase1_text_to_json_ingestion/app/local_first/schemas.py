"""
Pydantic schemas for the v2 Local-First Private Locker & Ephemeral AI interface.
"""
from typing import Any, List, Optional
from pydantic import BaseModel, Field


class LocalFirstRegisterRequest(BaseModel):
    password: str = Field(..., min_length=8)


class LocalFirstRegisterResponse(BaseModel):
    identity_id: str
    recovery_key: str


class LocalFirstUnlockRequest(BaseModel):
    password: str


class LocalFirstUnlockResponse(BaseModel):
    token: str
    expires_in_seconds: int = 120


class LocalFirstChangePasswordRequest(BaseModel):
    old_password: str
    new_password: str = Field(..., min_length=8)


class LocalFirstRecoverRequest(BaseModel):
    recovery_key: str
    new_password: str = Field(..., min_length=8)


class LocalFirstRecoverResponse(BaseModel):
    message: str
    new_recovery_key: str


class LocalFirstStatusResponse(BaseModel):
    has_locker: bool
    exists: bool
    locked_out: bool
    status: str


# --- Ephemeral Consent-Based AI Schemas ---
class EphemeralAiConsent(BaseModel):
    consent_granted: bool
    purpose: str = Field(..., description="e.g. semantic_extraction, embedding_generation, question_answering")
    retention_policy: str = Field("immediate_destruction", description="Must be 'immediate_destruction'")


class EphemeralExtractionRequest(BaseModel):
    consent: EphemeralAiConsent
    text: str


class EphemeralExtractionResponse(BaseModel):
    clean_text: str
    entities: dict[str, Any]
    semantics: dict[str, Any]
    temporal: dict[str, Any]


class EphemeralEmbeddingRequest(BaseModel):
    consent: EphemeralAiConsent
    texts: List[str]


class EphemeralEmbeddingResponse(BaseModel):
    embeddings: List[List[float]]
    dimension: int


class EphemeralQaMemoryItem(BaseModel):
    id: str
    title: Optional[str] = None
    text: str


class EphemeralChatTurn(BaseModel):
    role: str = Field(..., description="'user' or 'assistant'")
    content: str
    timestamp: Optional[str] = None


class EphemeralQaRequest(BaseModel):
    consent: EphemeralAiConsent
    query: str
    selected_context: Optional[List[str]] = Field(default_factory=list, description="Plaintext snippets approved by user")
    memories: Optional[List[EphemeralQaMemoryItem]] = Field(default_factory=list, description="Structured private memories for grounding")
    conversation_history: List[EphemeralChatTurn] = Field(default_factory=list, description="Bounded recent conversation turns")
    max_context_turns: int = Field(default=8, ge=0, le=20)


class EphemeralQaSourceReference(BaseModel):
    memory_id: str
    title: Optional[str] = None
    snippet: str


class EphemeralQaResponse(BaseModel):
    query: str
    answer: str
    confidence: float
    source_memory_ids: List[str] = Field(default_factory=list)
    source_references: List[EphemeralQaSourceReference] = Field(default_factory=list)
    rewritten_query: Optional[str] = None
    needs_clarification: bool = False
    clarification_question: Optional[str] = None


class EphemeralTextSummaryRequest(BaseModel):
    consent: EphemeralAiConsent
    text: str


class EphemeralTextSummaryResponse(BaseModel):
    summary: str


class EphemeralImageUnderstandingRequest(BaseModel):
    consent: EphemeralAiConsent
    image_base64: str = Field(..., description="Base64 encoded image data")
    filename: Optional[str] = "image.jpg"
    content_type: Optional[str] = "image/jpeg"


class EphemeralImageUnderstandingResponse(BaseModel):
    description: str
    summary: str


class EphemeralAudioTranscriptionRequest(BaseModel):
    consent: EphemeralAiConsent
    audio_base64: str = Field(..., description="Base64 encoded audio data")
    filename: Optional[str] = "audio.m4a"
    content_type: Optional[str] = "audio/m4a"


class EphemeralAudioTranscriptionResponse(BaseModel):
    transcript: str
