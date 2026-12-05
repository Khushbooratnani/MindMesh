import os
import uuid
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.auth import get_strictly_authenticated_user as get_current_user
from app.config import settings
from app.database.connection.session import get_db_session
from app.database.models.user import UserModel
from app.local_first.cloud_database import get_private_cloud_session
from app.local_first.cloud_models import EncryptedCloudMediaModel, EncryptedCloudMemoryModel
from app.services.locker_service import LockerService

router = APIRouter(prefix="/api/v1/locker/cloud", tags=["private_cloud"])


class StoreCloudMemoryRequest(BaseModel):
    ciphertext_payload: str = Field(..., description="Client-side AES-256-GCM encrypted payload")
    iv: str = Field(..., description="Hex or base64 initialization vector")
    auth_tag: str = Field(..., description="Hex or base64 GCM authentication tag")
    media_blob_id: Optional[str] = None
    media_type: str = Field(default="text")


async def _verify_locker_session(
    fastapi_req: Request,
    current_user: UserModel,
    core_db: AsyncSession,
) -> None:
    locker_token = fastapi_req.headers.get("X-Locker-Token")
    if not locker_token:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Active Private Locker session required (missing X-Locker-Token).",
        )
    locker_svc = LockerService(core_db)
    active = await locker_svc.get_active_locker_session(current_user.id, locker_token)
    if not active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Private Locker session expired or invalid.",
        )


@router.post("/memories")
async def store_encrypted_cloud_memory(
    request: StoreCloudMemoryRequest,
    fastapi_req: Request,
    current_user: UserModel = Depends(get_current_user),
    core_db: AsyncSession = Depends(get_db_session),
    cloud_db: AsyncSession = Depends(get_private_cloud_session),
) -> Dict[str, Any]:
    """Store a client-side AES-256-GCM encrypted private memory in the separate encrypted cloud database."""
    await _verify_locker_session(fastapi_req, current_user, core_db)

    record = EncryptedCloudMemoryModel(
        owner_id=current_user.id,
        ciphertext_payload=request.ciphertext_payload,
        iv=request.iv,
        auth_tag=request.auth_tag,
        media_blob_id=request.media_blob_id,
        media_type=request.media_type,
    )
    cloud_db.add(record)
    await cloud_db.commit()
    await cloud_db.refresh(record)

    return {
        "id": str(record.id),
        "status": "encrypted_cloud_stored",
        "created_at": record.created_at.isoformat(),
        "storage_mode": "ENCRYPTED_CLOUD",
    }


@router.get("/memories")
async def list_encrypted_cloud_memories(
    fastapi_req: Request,
    current_user: UserModel = Depends(get_current_user),
    core_db: AsyncSession = Depends(get_db_session),
    cloud_db: AsyncSession = Depends(get_private_cloud_session),
) -> List[Dict[str, Any]]:
    """Retrieve all encrypted cloud memories for the authenticated owner."""
    await _verify_locker_session(fastapi_req, current_user, core_db)

    stmt = (
        select(EncryptedCloudMemoryModel)
        .where(
            and_(
                EncryptedCloudMemoryModel.owner_id == current_user.id,
                EncryptedCloudMemoryModel.is_deleted == False,
            )
        )
        .order_by(EncryptedCloudMemoryModel.created_at.desc())
    )
    rows = (await cloud_db.execute(stmt)).scalars().all()

    return [
        {
            "id": str(m.id),
            "ciphertext_payload": m.ciphertext_payload,
            "iv": m.iv,
            "auth_tag": m.auth_tag,
            "media_blob_id": m.media_blob_id,
            "media_type": m.media_type,
            "created_at": m.created_at.isoformat(),
            "storage_mode": "ENCRYPTED_CLOUD",
        }
        for m in rows
    ]


@router.delete("/memories/{memory_id}")
async def delete_encrypted_cloud_memory(
    memory_id: uuid.UUID,
    fastapi_req: Request,
    current_user: UserModel = Depends(get_current_user),
    core_db: AsyncSession = Depends(get_db_session),
    cloud_db: AsyncSession = Depends(get_private_cloud_session),
) -> Dict[str, str]:
    """Delete an encrypted cloud memory. Strictly isolated to the owner."""
    await _verify_locker_session(fastapi_req, current_user, core_db)

    stmt = select(EncryptedCloudMemoryModel).where(
        and_(
            EncryptedCloudMemoryModel.id == memory_id,
            EncryptedCloudMemoryModel.owner_id == current_user.id,
        )
    )
    record = (await cloud_db.execute(stmt)).scalar_one_or_none()

    if not record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Encrypted cloud memory not found.",
        )

    record.is_deleted = True
    await cloud_db.commit()

    return {"message": "Encrypted cloud memory deleted successfully."}


@router.post("/media")
async def upload_encrypted_media_blob(
    fastapi_req: Request,
    file: UploadFile = File(...),
    current_user: UserModel = Depends(get_current_user),
    core_db: AsyncSession = Depends(get_db_session),
    cloud_db: AsyncSession = Depends(get_private_cloud_session),
) -> Dict[str, Any]:
    """Upload a client-side encrypted media blob to protected separate storage."""
    await _verify_locker_session(fastapi_req, current_user, core_db)

    storage_dir = getattr(settings, "encrypted_cloud_media_path", "/home/coeai/mindmesh_copy/encrypted_cloud_media")
    os.makedirs(storage_dir, exist_ok=True)

    blob_id = uuid.uuid4()
    blob_filename = f"{blob_id}.bin"
    file_path = os.path.join(storage_dir, blob_filename)

    content = await file.read()
    file_size = len(content)

    with open(file_path, "wb") as f:
        f.write(content)

    media_record = EncryptedCloudMediaModel(
        id=blob_id,
        owner_id=current_user.id,
        blob_filename=blob_filename,
        file_size=file_size,
        content_type=file.content_type or "application/octet-stream",
    )
    cloud_db.add(media_record)
    await cloud_db.commit()

    return {
        "media_blob_id": str(blob_id),
        "file_size": file_size,
        "status": "encrypted_media_stored",
    }


@router.get("/media/{blob_id}")
async def download_encrypted_media_blob(
    blob_id: uuid.UUID,
    fastapi_req: Request,
    current_user: UserModel = Depends(get_current_user),
    core_db: AsyncSession = Depends(get_db_session),
    cloud_db: AsyncSession = Depends(get_private_cloud_session),
):
    """Download an encrypted media blob. Requires owner authorization and active locker session."""
    await _verify_locker_session(fastapi_req, current_user, core_db)

    stmt = select(EncryptedCloudMediaModel).where(
        and_(
            EncryptedCloudMediaModel.id == blob_id,
            EncryptedCloudMediaModel.owner_id == current_user.id,
        )
    )
    record = (await cloud_db.execute(stmt)).scalar_one_or_none()

    if not record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Encrypted media blob not found or unauthorized.",
        )

    storage_dir = getattr(settings, "encrypted_cloud_media_path", "/home/coeai/mindmesh_copy/encrypted_cloud_media")
    file_path = os.path.join(storage_dir, record.blob_filename)

    if not os.path.exists(file_path):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Encrypted media file missing from storage.",
        )

    return FileResponse(
        path=file_path,
        media_type="application/octet-stream",
        filename=f"encrypted_{blob_id}.bin",
    )
