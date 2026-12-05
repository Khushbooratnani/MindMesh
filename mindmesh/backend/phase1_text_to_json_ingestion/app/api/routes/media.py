import mimetypes
from pathlib import Path
from typing import Optional
import uuid

from fastapi import APIRouter, HTTPException, Depends, Query, Request, status
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import or_, select, text

from app.storage.file_storage import FileStorage
from app.api.dependencies.auth import get_active_locker_session
from app.database.connection.session import get_db_session
from app.database.models.user import UserModel
from app.database.models.raw_input import RawInputModel
from app.database.models.phase1_output import Phase1OutputModel
from app.core.enums import Privacy
from app.services.auth_service import AuthService
from app.services.authz_service import AuthorizationService
from app.services.media_token_service import verify_media_token

router = APIRouter(prefix="/api/v1/media", tags=["media"])
_bearer_scheme = HTTPBearer(auto_error=False)

EXPLICIT_MIME_MAP: dict[str, str] = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".heic": "image/heic",
    ".m4a": "audio/mp4",
    ".mp4": "audio/mp4",
    ".aac": "audio/aac",
    ".mp3": "audio/mpeg",
    ".mpeg": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".oga": "audio/ogg",
    ".webm": "audio/webm",
    ".flac": "audio/flac",
}


async def _resolve_authenticated_media_user(
    storage_key: str,
    mtoken: Optional[str],
    credentials: Optional[HTTPAuthorizationCredentials],
    db: AsyncSession,
) -> tuple[UserModel, bool]:
    """Strictly authenticate media access via Bearer session token OR signed mtoken.

    Never falls back to an unauthenticated development user on direct URL access.
    """
    if credentials and credentials.credentials:
        auth_service = AuthService(db)
        user = await auth_service.get_active_user_from_token(credentials.credentials)
        if not user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired session token",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return user, False

    if mtoken:
        verified = verify_media_token(mtoken, storage_key)
        if not verified:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired media access token",
            )
        token_user_id, token_locker_auth = verified
        user = (
            await db.execute(select(UserModel).where(UserModel.id == token_user_id))
        ).scalar_one_or_none()
        if not user or not getattr(user, "is_active", True):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Media token user is no longer active",
            )
        return user, token_locker_auth

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required to access media",
        headers={"WWW-Authenticate": "Bearer"},
    )


@router.get("/{storage_key:path}")
async def get_media_file(
    storage_key: str,
    fastapi_req: Request,
    mtoken: Optional[str] = Query(default=None),
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer_scheme),
    db: AsyncSession = Depends(get_db_session),
):
    """Retrieve original binary image or audio asset with strict ACL check and HTTP Range streaming."""
    clean_key = storage_key.replace("\\", "/").strip("/")
    key_stem = Path(clean_key).stem

    current_user, token_locker_auth = await _resolve_authenticated_media_user(
        storage_key=clean_key,
        mtoken=mtoken,
        credentials=credentials,
        db=db,
    )

    # Dialect-agnostic media asset lookup matching storage_key, relative_path, or stem
    dialect_name = db.bind.dialect.name if db.bind else ""
    if dialect_name == "postgresql":
        stmt = (
            select(RawInputModel)
            .where(
                and_clause := (
                    RawInputModel.is_deleted == False  # noqa: E712
                ),
                or_(
                    text("structured_payload->>'storage_key' = :key").bindparams(key=clean_key),
                    text("structured_payload->>'relative_path' = :key").bindparams(key=clean_key),
                    text("structured_payload->>'storage_key' = :stem").bindparams(stem=key_stem),
                ),
            )
            .order_by(RawInputModel.received_at.desc())
        )
        result = await db.execute(stmt)
        raw_input = result.scalars().first()
    else:
        res = await db.execute(select(RawInputModel))
        all_raw = res.scalars().all()
        raw_input = None
        for r in all_raw:
            if getattr(r, "is_deleted", False):
                continue
            st = r.structured_payload or {}
            if st.get("storage_key") in (clean_key, key_stem) or st.get("relative_path") == clean_key:
                raw_input = r
                break

    if not raw_input or getattr(raw_input, "is_deleted", False):
        raise HTTPException(status_code=404, detail="Media asset not found")

    p1_stmt = select(Phase1OutputModel).where(Phase1OutputModel.raw_input_id == raw_input.id)
    p1_res = await db.execute(p1_stmt)
    phase1 = p1_res.scalars().first()
    if phase1 and getattr(phase1, "is_deleted", False):
        raise HTTPException(status_code=404, detail="Media asset not found")

    locker_session_valid = bool(token_locker_auth)
    is_private_locker = (phase1 and phase1.privacy == Privacy.PRIVATE_LOCKER.value) or (
        not phase1 and raw_input.privacy == Privacy.PRIVATE_LOCKER.value
    )
    if is_private_locker and not locker_session_valid:
        try:
            await get_active_locker_session(fastapi_req, current_user, db)
            locker_session_valid = True
        except Exception:
            raise HTTPException(status_code=403, detail="Unauthorized to access this private media")

    if phase1:
        if not await AuthorizationService.can_read_memory(
            db, current_user.id, phase1.memory_id, locker_session_valid
        ):
            raise HTTPException(status_code=403, detail="Unauthorized to access this media")
    else:
        if raw_input.privacy == Privacy.PRIVATE_LOCKER.value:
            if raw_input.owner_id != current_user.id or not locker_session_valid:
                raise HTTPException(status_code=403, detail="Unauthorized to access this private media")
        elif raw_input.group_id:
            try:
                from app.services.group_service import GroupService
                gid = uuid.UUID(str(raw_input.group_id))
                await GroupService.verify_membership(db, gid, current_user.id)
            except Exception:
                raise HTTPException(status_code=403, detail="Unauthorized to access this group media")
        elif raw_input.owner_id != current_user.id:
            raise HTTPException(status_code=403, detail="Unauthorized to access this media")

    storage = FileStorage()
    try:
        file_path = storage.get_file_path(clean_key)
        if not file_path.exists() or not file_path.is_file():
            raise HTTPException(status_code=404, detail=f"File not found: {clean_key}")
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    ext = file_path.suffix.lower()
    st_payload = raw_input.structured_payload or {}
    stored_mime = st_payload.get("content_type")
    if ext in EXPLICIT_MIME_MAP:
        media_type = EXPLICIT_MIME_MAP[ext]
    elif stored_mime and stored_mime != "audio/m4a" and stored_mime != "audio/x-m4a":
        media_type = stored_mime
    else:
        guessed, _ = mimetypes.guess_type(str(file_path))
        media_type = "audio/mp4" if guessed in ("audio/m4a", "audio/x-m4a") else (guessed or "application/octet-stream")

    return FileResponse(
        path=file_path,
        media_type=media_type,
        content_disposition_type="inline",
        headers={
            "Cache-Control": "private, max-age=3600",
        },
    )
