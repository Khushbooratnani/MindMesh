from pydantic import BaseModel, Field

from app.core.enums import MediaType, Privacy


class CurrentUser(BaseModel):
    id: str


class BaseIngestionRequest(BaseModel):
    media_type: MediaType
    group_id: str | None = None
    privacy: Privacy = Privacy.GROUP
    is_anonymous: bool = False
    allowed_users: list[str] = Field(default_factory=list)
    location_name: str | None = None
    latitude: float | None = None
    longitude: float | None = None


class TextIngestionRequest(BaseIngestionRequest):
    media_type: MediaType = MediaType.TEXT
    text: str


class MemoryUpdateRequest(BaseModel):
    text: str | None = None
    user_context: str | None = None
    summary: str | None = None
    location_name: str | None = None
    latitude: float | None = None
    longitude: float | None = None
