import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any
import uuid

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile, Request, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, or_, func, exists, delete

from app.config import settings
from app.core.enums import Privacy, GroupRole
from app.database.connection.session import get_db_session
from app.database.models.raw_input import RawInputModel
from app.database.models.user import UserModel
from app.database.models.groups import GroupMemberModel, GroupModel, MemoryGroupAccessModel, GroupFeedReferenceModel, MemoryUserAccessModel
from app.database.models.location import LocationModel, MemoryLocationModel
from app.database.models.phase1_output import Phase1OutputModel
from app.database.models.phase2_embedding import Phase2EmbeddingModel
from app.database.repositories.phase1_output_repo import Phase1OutputRepository
from app.database.repositories.phase2_embedding_repo import Phase2EmbeddingRepository
from app.database.repositories.raw_input_repo import RawInputRepository
from app.orchestration.orchestrator import MindMeshOrchestrator
from app.schemas.ingestion_request import CurrentUser, MemoryUpdateRequest, TextIngestionRequest
from app.schemas.memory_output import MemoryV1
from app.schemas.search_schemas import MemorySearchRequest, MemorySearchResponse, NearbySearchRequest
from app.schemas.group import ShareMemoryRequest, RevokeMemoryShareRequest, MemorySharesResponse
from app.services.authz_service import AuthorizationService
from app.services.crypto_service import locker_crypto
from app.services.geocoding_service import LocationIQGeocoder
from app.services.ingestion_service import IngestionService
from app.services.media_token_service import build_signed_media_url
from app.services.memory_search_service import MemorySearchService
from app.services.phase2_service import Phase2Service
from app.services.share_service import ShareService
from app.services.group_service import GroupService
from app.storage.file_storage import FileStorage
from app.api.dependencies.auth import get_current_user, get_active_locker_session

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/memories", tags=["memories"])


def get_ingestion_service() -> IngestionService:
    return IngestionService()


def get_orchestrator(
    session: AsyncSession = Depends(get_db_session),
    ingestion_service: IngestionService = Depends(get_ingestion_service),
) -> MindMeshOrchestrator:
    raw_input_repo = RawInputRepository(session)
    phase1_output_repo = Phase1OutputRepository(session)
    phase2_repo = Phase2EmbeddingRepository(session)
    phase2_service = Phase2Service(
        phase1_output_repo=phase1_output_repo,
        phase2_embedding_repo=phase2_repo,
        session=session,
    )
    return MindMeshOrchestrator(
        raw_input_repo=raw_input_repo,
        phase1_output_repo=phase1_output_repo,
        ingestion_service=ingestion_service,
        phase2_service=phase2_service,
    )


async def _handle_group_ingestion_pre(
    group_id_str: str | None, privacy: Privacy, user_id: str, db: AsyncSession
) -> uuid.UUID | None:
    if not group_id_str:
        return None
    if privacy == Privacy.PRIVATE_LOCKER:
        raise HTTPException(
            status_code=400,
            detail="Private locker memories cannot be associated with a group.",
        )
    try:
        target_gid = uuid.UUID(str(group_id_str))
    except (ValueError, TypeError):
        return None

    # Enforce active membership and upload permissions (OWNER, ADMIN, CONTRIBUTOR, MEMBER)
    await GroupService.verify_membership(
        session=db,
        group_id=target_gid,
        user_id=user_id,
        required_roles=[
            GroupRole.OWNER.value,
            GroupRole.ADMIN.value,
            GroupRole.CONTRIBUTOR.value,
            GroupRole.MEMBER.value,
        ],
    )
    return target_gid


async def _handle_group_ingestion_post(
    target_gid: uuid.UUID | None, memory_id: str, user_id: str, db: AsyncSession
) -> None:
    if not target_gid:
        return
    db.add(
        MemoryGroupAccessModel(
            memory_id=memory_id,
            group_id=target_gid,
            granted_by=user_id,
        )
    )
    db.add(
        GroupFeedReferenceModel(
            memory_id=memory_id,
            group_id=target_gid,
            shared_by=user_id,
        )
    )
    await db.commit()


async def _persist_memory_locations(
    db: AsyncSession,
    memory: MemoryV1,
    explicit_location: str | None = None,
    explicit_lat: float | None = None,
    explicit_lon: float | None = None,
    replace_existing: bool = False,
) -> tuple[str | None, float | None, float | None]:
    """Persist explicit and extracted places into locations + memory_locations."""
    if replace_existing:
        await db.execute(
            delete(MemoryLocationModel).where(MemoryLocationModel.memory_id == memory.memory_id)
        )

    candidates: list[tuple[str, float | None, float | None, str, bool]] = []
    if explicit_location and explicit_location.strip():
        candidates.append((explicit_location.strip(), explicit_lat, explicit_lon, "user", True))
    elif explicit_lat is not None and explicit_lon is not None:
        coord_label = f"{explicit_lat:.5f}, {explicit_lon:.5f}"
        candidates.append((coord_label, explicit_lat, explicit_lon, "user_gps", True))

    extracted_places = list(
        dict.fromkeys(
            [p.strip() for p in (memory.entities.places or []) + (memory.entities.locations or []) if p and p.strip()]
        )
    )
    for idx, place in enumerate(extracted_places[:3]):
        if explicit_location and place.lower() == explicit_location.strip().lower():
            continue
        candidates.append((place, None, None, "extraction", len(candidates) == 0 and idx == 0))

    if not candidates:
        return None, None, None

    geocoder = LocationIQGeocoder()
    primary_display: str | None = None
    primary_lat: float | None = None
    primary_lon: float | None = None
    linked_loc_ids: set[int] = set()

    for loc_name, lat, lon, src, is_prim in candidates:
        display_name = loc_name
        resolved_lat = lat
        resolved_lon = lon

        if resolved_lat is None or resolved_lon is None:
            try:
                geo = await asyncio.to_thread(geocoder.geocode, loc_name, True)
                if geo:
                    display_name = str(geo.get("location") or loc_name)
                    resolved_lat = float(geo["latitude"]) if geo.get("latitude") is not None else None
                    resolved_lon = float(geo["longitude"]) if geo.get("longitude") is not None else None
            except Exception as exc:
                logger.debug("Geocode skipped for '%s': %s", loc_name, exc)

        if resolved_lat is None or resolved_lon is None:
            if is_prim and primary_display is None:
                primary_display = display_name
            continue

        norm_name = loc_name.strip().lower()[:250]
        loc_row = (
            await db.execute(select(LocationModel).where(LocationModel.normalized_name == norm_name))
        ).scalars().first()
        if not loc_row:
            loc_row = LocationModel(
                normalized_name=norm_name,
                display_name=display_name[:512],
                latitude=float(resolved_lat),
                longitude=float(resolved_lon),
                source=src,
                confidence=1.0 if src.startswith("user") else 0.85,
            )
            db.add(loc_row)
            await db.flush()

        if loc_row.location_id not in linked_loc_ids:
            existing_link = (
                await db.execute(
                    select(MemoryLocationModel).where(
                        and_(
                            MemoryLocationModel.memory_id == memory.memory_id,
                            MemoryLocationModel.location_id == loc_row.location_id,
                        )
                    )
                )
            ).scalars().first()
            if not existing_link:
                db.add(
                    MemoryLocationModel(
                        memory_id=memory.memory_id,
                        location_id=loc_row.location_id,
                        source=src,
                        confidence=1.0 if src.startswith("user") else 0.85,
                        is_primary=is_prim,
                    )
                )
            linked_loc_ids.add(loc_row.location_id)

        if is_prim or primary_display is None:
            primary_display = loc_row.display_name
            primary_lat = loc_row.latitude
            primary_lon = loc_row.longitude

    await db.commit()

    # Also store primary location metadata inside phase1_outputs.payload['system'] for fast readback
    if primary_display:
        p1_row = (
            await db.execute(select(Phase1OutputModel).where(Phase1OutputModel.memory_id == memory.memory_id))
        ).scalars().first()
        if p1_row and isinstance(p1_row.payload, dict):
            updated_payload = dict(p1_row.payload)
            sys_block = dict(updated_payload.get("system") or {})
            sys_block["location"] = primary_display
            if primary_lat is not None and primary_lon is not None:
                sys_block["latitude"] = primary_lat
                sys_block["longitude"] = primary_lon
            updated_payload["system"] = sys_block
            ent_block = dict(updated_payload.get("entities") or {})
            places_list = list(ent_block.get("places") or [])
            if explicit_location and explicit_location.strip() and explicit_location.strip() not in places_list:
                places_list.insert(0, explicit_location.strip())
                ent_block["places"] = places_list
                updated_payload["entities"] = ent_block
                memory.entities.places = places_list
            p1_row.payload = updated_payload
            await db.commit()

    memory.location = primary_display
    memory.latitude = primary_lat
    memory.longitude = primary_lon
    return primary_display, primary_lat, primary_lon


def _validate_non_public_destination(privacy: Privacy, target_gid: uuid.UUID | None) -> None:
    """Enforce that globally public memories are rejected and Group memories have a valid group_id."""
    if privacy == Privacy.PUBLIC:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Public memories are no longer supported. Please save to a Group or Private Locker.",
        )
    if privacy == Privacy.GROUP and not target_gid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A valid group_id is required when saving a Group memory.",
        )


@router.post("/ingest", response_model=MemoryV1)
async def ingest_memory(
    request: TextIngestionRequest,
    response: Response,
    fastapi_req: Request,
    current_user: UserModel = Depends(get_current_user),
    orchestrator: MindMeshOrchestrator = Depends(get_orchestrator),
    db: AsyncSession = Depends(get_db_session),
) -> MemoryV1:
    if request.privacy == Privacy.PUBLIC:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Public memories are no longer supported. Please save to a Group or Private Locker.",
        )
    target_gid = await _handle_group_ingestion_pre(
        request.group_id, request.privacy, current_user.id, db
    )
    if target_gid:
        request.privacy = Privacy.GROUP
    _validate_non_public_destination(request.privacy, target_gid)
    if getattr(request, "is_anonymous", False) and not target_gid:
        raise HTTPException(
            status_code=400,
            detail="Anonymous posting is only permitted within groups.",
        )
    if request.privacy == Privacy.PRIVATE_LOCKER:
        await get_active_locker_session(fastapi_req, current_user, db)

    result = await orchestrator.process_text_ingestion_result(request, current_user)
    await _handle_group_ingestion_post(target_gid, result.memory.memory_id, current_user.id, db)
    await _persist_memory_locations(
        db,
        result.memory,
        explicit_location=request.location_name,
        explicit_lat=request.latitude,
        explicit_lon=request.longitude,
    )
    await db.commit()

    response.headers["X-Raw-Input-Id"] = str(result.raw_input_id)
    response.headers["X-Phase1-Output-Id"] = str(result.phase1_output_id)
    return result.memory


@router.post("/ingest/image", response_model=MemoryV1)
async def ingest_image_memory(
    response: Response,
    media_type: str = Form(...),
    file: UploadFile = File(...),
    context: str | None = Form(None),
    group_id: str | None = Form(None),
    privacy: Privacy = Form(Privacy.GROUP),
    is_anonymous: bool = Form(False),
    allowed_users: str = Form("[]"),
    location_name: str | None = Form(None),
    latitude: float | None = Form(None),
    longitude: float | None = Form(None),
    fastapi_req: Request = None,
    current_user: UserModel = Depends(get_current_user),
    orchestrator: MindMeshOrchestrator = Depends(get_orchestrator),
    db: AsyncSession = Depends(get_db_session),
) -> MemoryV1:
    if privacy == Privacy.PUBLIC:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Public memories are no longer supported. Please save to a Group or Private Locker.",
        )
    target_gid = await _handle_group_ingestion_pre(group_id, privacy, current_user.id, db)
    if target_gid:
        privacy = Privacy.GROUP
    _validate_non_public_destination(privacy, target_gid)
    if is_anonymous and not target_gid:
        raise HTTPException(
            status_code=400,
            detail="Anonymous posting is only permitted within groups.",
        )
    if privacy == Privacy.PRIVATE_LOCKER:
        await get_active_locker_session(fastapi_req, current_user, db)

    if media_type != "image":
        from app.core.errors import UnsupportedMediaTypeError

        raise UnsupportedMediaTypeError("Image endpoint only accepts media_type=image.")

    file_bytes = await file.read()
    result = await orchestrator.process_image_ingestion_result(
        file_bytes=file_bytes,
        filename=file.filename or "upload",
        content_type=file.content_type,
        context=context,
        group_id=group_id,
        privacy=privacy,
        is_anonymous=is_anonymous,
        allowed_users=_parse_allowed_users(allowed_users),
        current_user=current_user,
    )
    await _handle_group_ingestion_post(target_gid, result.memory.memory_id, current_user.id, db)
    await _persist_memory_locations(
        db,
        result.memory,
        explicit_location=location_name,
        explicit_lat=latitude,
        explicit_lon=longitude,
    )
    if result.memory.media and result.memory.media.storage_key:
        result.memory.media.url = build_signed_media_url(
            result.memory.media.storage_key,
            current_user.id,
            locker_authorized=(privacy == Privacy.PRIVATE_LOCKER),
        )
    await db.commit()

    response.headers["X-Raw-Input-Id"] = str(result.raw_input_id)
    response.headers["X-Phase1-Output-Id"] = str(result.phase1_output_id)
    return result.memory


@router.post("/ingest/audio", response_model=MemoryV1)
async def ingest_audio_memory(
    response: Response,
    media_type: str = Form("audio"),
    file: UploadFile = File(...),
    context: str | None = Form(None),
    group_id: str | None = Form(None),
    privacy: Privacy = Form(Privacy.GROUP),
    is_anonymous: bool = Form(False),
    allowed_users: str = Form("[]"),
    location_name: str | None = Form(None),
    latitude: float | None = Form(None),
    longitude: float | None = Form(None),
    fastapi_req: Request = None,
    current_user: UserModel = Depends(get_current_user),
    orchestrator: MindMeshOrchestrator = Depends(get_orchestrator),
    db: AsyncSession = Depends(get_db_session),
) -> MemoryV1:
    if privacy == Privacy.PUBLIC:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Public memories are no longer supported. Please save to a Group or Private Locker.",
        )
    target_gid = await _handle_group_ingestion_pre(group_id, privacy, current_user.id, db)
    if target_gid:
        privacy = Privacy.GROUP
    _validate_non_public_destination(privacy, target_gid)
    if is_anonymous and not target_gid:
        raise HTTPException(
            status_code=400,
            detail="Anonymous posting is only permitted within groups.",
        )
    if privacy == Privacy.PRIVATE_LOCKER:
        await get_active_locker_session(fastapi_req, current_user, db)

    if media_type != "audio":
        from app.core.errors import UnsupportedMediaTypeError

        raise UnsupportedMediaTypeError("Audio endpoint only accepts media_type=audio.")

    file_bytes = await file.read()
    result = await orchestrator.process_audio_ingestion_result(
        file_bytes=file_bytes,
        filename=file.filename or "upload.audio",
        content_type=file.content_type,
        context=context,
        group_id=group_id,
        privacy=privacy,
        is_anonymous=is_anonymous,
        allowed_users=_parse_allowed_users(allowed_users),
        current_user=current_user,
    )
    await _handle_group_ingestion_post(target_gid, result.memory.memory_id, current_user.id, db)
    await _persist_memory_locations(
        db,
        result.memory,
        explicit_location=location_name,
        explicit_lat=latitude,
        explicit_lon=longitude,
    )
    if result.memory.media and result.memory.media.storage_key:
        result.memory.media.url = build_signed_media_url(
            result.memory.media.storage_key,
            current_user.id,
            locker_authorized=(privacy == Privacy.PRIVATE_LOCKER),
        )
    await db.commit()

    response.headers["X-Raw-Input-Id"] = str(result.raw_input_id)
    response.headers["X-Phase1-Output-Id"] = str(result.phase1_output_id)
    return result.memory


def _parse_allowed_users(value: str) -> list[str]:
    if not value:
        return []
    parsed = json.loads(value)
    if not isinstance(parsed, list) or not all(isinstance(item, str) for item in parsed):
        raise ValueError("allowed_users must be a JSON array of strings.")
    return parsed


@router.get("/inventory")
async def get_memories_inventory(
    current_user: UserModel = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    """Read-only diagnostic endpoint to inspect persisted raw_inputs for the caller. Disabled in production."""
    if settings.app_env.lower() in ("production", "prod"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Diagnostic inventory endpoint is disabled in production.",
        )

    from sqlalchemy.orm import selectinload

    stmt = (
        select(RawInputModel)
        .options(selectinload(RawInputModel.phase1_outputs))
        .where(
            and_(
                RawInputModel.owner_id == current_user.id,
                RawInputModel.privacy != "PRIVATE_LOCKER",
            )
        )
        .order_by(RawInputModel.received_at.asc())
    )
    result = await session.execute(stmt)
    raw_inputs = result.scalars().all()

    inventory = []
    for r in raw_inputs:
        for p in r.phase1_outputs:
            if p.privacy == "PRIVATE_LOCKER":
                continue
            inventory.append({
                "raw_input_id": str(r.id),
                "media_type": r.media_type,
                "raw_payload": locker_crypto.decrypt(r.raw_payload) if r.raw_payload else "",
                "structured_payload": r.structured_payload,
                "raw_status": r.status,
                "phase1_output_id": str(p.id),
                "memory_id": p.memory_id,
                "phase1_status": p.processing_status,
                "created_at": p.created_at.isoformat() if p.created_at else None,
            })
    return inventory


@router.get("/feed")
async def get_raw_feed(
    limit: int = 150,
    offset: int = 0,
    group_id: str | None = None,
    fastapi_req: Request = None,
    current_user: UserModel = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Production stream feed powered by PostgreSQL raw_inputs joined with canonical phase1_outputs MemoryV1."""
    repo = RawInputRepository(session)

    if group_id:
        from sqlalchemy.orm import selectinload

        # 1. Require valid group and authenticated active membership
        try:
            target_gid = uuid.UUID(str(group_id))
        except (ValueError, TypeError):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Invalid group identifier format: '{group_id}'.",
            )

        # Enforce membership check: raises 404 if not found / 403 if not member
        await GroupService.verify_membership(
            session=session,
            group_id=target_gid,
            user_id=current_user.id,
        )

        # Shared memories subquery via MemoryGroupAccessModel
        shared_raw_ids = select(Phase1OutputModel.raw_input_id).where(
            and_(
                Phase1OutputModel.privacy != "PRIVATE_LOCKER",
                Phase1OutputModel.is_deleted == False,
                exists().where(
                    and_(
                        MemoryGroupAccessModel.memory_id == Phase1OutputModel.memory_id,
                        MemoryGroupAccessModel.group_id == target_gid,
                    )
                ),
            )
        )

        stmt = (
            select(RawInputModel)
            .options(selectinload(RawInputModel.phase1_outputs))
            .where(
                and_(
                    RawInputModel.privacy != "PRIVATE_LOCKER",
                    RawInputModel.is_deleted == False,
                    or_(
                        RawInputModel.group_id == str(target_gid),
                        RawInputModel.group_id == group_id,
                        RawInputModel.id.in_(shared_raw_ids),
                    ),
                )
            )
            .order_by(RawInputModel.received_at.desc())
            .offset(offset)
            .limit(limit)
        )
        result = await session.execute(stmt)
        raw_inputs = result.scalars().all()

        count_stmt = select(func.count(RawInputModel.id)).where(
            and_(
                RawInputModel.privacy != "PRIVATE_LOCKER",
                RawInputModel.is_deleted == False,
                or_(
                    RawInputModel.group_id == str(target_gid),
                    RawInputModel.group_id == group_id,
                    RawInputModel.id.in_(shared_raw_ids),
                ),
            )
        )
        total_count = (await session.execute(count_stmt)).scalar() or 0
    else:
        raw_inputs = await repo.get_feed(
            user_id=current_user.id, limit=limit, offset=offset, include_private=False
        )
        total_count = await repo.get_total_count(user_id=current_user.id, include_private=False)

    # Resolve originating group_id and group_name for authorized feed items
    memory_group_map: dict[str, str] = {}
    group_name_map: dict[str, str] = {}
    candidate_gids: set[uuid.UUID] = set()
    p1_mem_ids = [r.phase1_outputs[0].memory_id for r in raw_inputs if r.phase1_outputs and r.phase1_outputs[0].memory_id]
    if p1_mem_ids and not group_id:
        mga_rows = (await session.execute(
            select(MemoryGroupAccessModel.memory_id, MemoryGroupAccessModel.group_id)
            .join(GroupMemberModel, GroupMemberModel.group_id == MemoryGroupAccessModel.group_id)
            .where(
                and_(
                    MemoryGroupAccessModel.memory_id.in_(p1_mem_ids),
                    GroupMemberModel.user_id == current_user.id,
                )
            )
        )).all()
        for mid, gid in mga_rows:
            if mid not in memory_group_map:
                memory_group_map[mid] = str(gid)
            candidate_gids.add(gid)

    for r in raw_inputs:
        if r.group_id:
            try:
                candidate_gids.add(uuid.UUID(str(r.group_id)))
            except (ValueError, TypeError):
                pass
    if group_id:
        try:
            candidate_gids.add(uuid.UUID(str(group_id)))
        except (ValueError, TypeError):
            pass

    if candidate_gids:
        grp_rows = (await session.execute(
            select(GroupModel.id, GroupModel.name).where(GroupModel.id.in_(candidate_gids))
        )).all()
        for gid, gname in grp_rows:
            group_name_map[str(gid)] = gname
    # Batch-load resolved locations for feed memories
    location_map: dict[str, tuple[str, float | None, float | None]] = {}
    if p1_mem_ids:
        loc_rows = (
            await session.execute(
                select(
                    MemoryLocationModel.memory_id,
                    LocationModel.display_name,
                    LocationModel.latitude,
                    LocationModel.longitude,
                    MemoryLocationModel.is_primary,
                )
                .join(LocationModel, LocationModel.location_id == MemoryLocationModel.location_id)
                .where(MemoryLocationModel.memory_id.in_(p1_mem_ids))
                .order_by(MemoryLocationModel.is_primary.desc(), MemoryLocationModel.confidence.desc())
            )
        ).all()
        for mid, dname, lat, lon, _ in loc_rows:
            if mid not in location_map:
                location_map[mid] = (dname, lat, lon)

    # Authoritative Contributor Attribution Resolution
    # Look up verified contributor handles and emails for memories in this authorized feed slice
    owner_ids = {r.owner_id for r in raw_inputs if r.owner_id}
    email_map: dict[str, str] = {}
    handle_map: dict[str, str] = {}
    if owner_ids:
        user_rows = (await session.execute(
            select(UserModel.id, UserModel.username, UserModel.handle, UserModel.email).where(UserModel.id.in_(owner_ids))
        )).all()
        for uid, uname, uhandle, uemail in user_rows:
            if uhandle:
                handle_map[uid] = uhandle
            if uemail:
                email_map[uid] = uemail
            elif uname and "@" in uname:
                email_map[uid] = uname
            elif uname:
                email_map[uid] = uname

    items = []
    for r in raw_inputs:
        is_anon = bool(getattr(r, "is_anonymous", False) or (r.phase1_outputs and getattr(r.phase1_outputs[0], "is_anonymous", False)))
        anon_name = getattr(r, "anonymous_name", None) or (getattr(r.phase1_outputs[0], "anonymous_name", None) if r.phase1_outputs else None) or "Anonymous Member"

        if is_anon:
            contrib_display = f"Contributed anonymously as: {anon_name}"
            contrib_email = None
            contrib_handle = None
        else:
            contrib_handle = handle_map.get(r.owner_id)
            contrib_email = email_map.get(r.owner_id)
            if contrib_handle:
                contrib_display = f"Contributed by @{contrib_handle}"
            elif contrib_email:
                contrib_display = f"Contributed by: {contrib_email}"
            else:
                contrib_display = "Contributor unavailable"

        is_owner = (r.owner_id == current_user.id)
        effective_owner_id = "ANONYMOUS" if is_anon else r.owner_id

        # Check if canonical phase1_output is available
        p1 = r.phase1_outputs[0] if r.phase1_outputs else None
        st = r.structured_payload or {}

        decrypted_raw = locker_crypto.decrypt(r.raw_payload) if r.raw_payload else ""

        if p1 and p1.payload:
            p1_payload = dict(p1.payload)
            p1_system = dict(p1_payload.get("system") or {})
            p1_content = dict(p1_payload.get("content") or {})
            p1_entities = p1_payload.get("entities") or {}
            p1_semantics = p1_payload.get("semantics") or {}
            p1_temporal = p1_payload.get("temporal") or {}
            p1_processing = p1_payload.get("processing") or {}
            media_obj = p1_payload.get("media")

            if is_anon:
                p1_system["owner_id"] = "ANONYMOUS"
                p1_system["is_anonymous"] = True
                p1_system["anonymous_name"] = anon_name
                if "contributor_handle" in p1_system:
                    p1_system["contributor_handle"] = None
                if "contributor_email" in p1_system:
                    p1_system["contributor_email"] = None

            # Decrypt content fields if encrypted
            for k in ("clean_text", "raw_text", "summary", "description"):
                if k in p1_content and p1_content[k]:
                    p1_content[k] = locker_crypto.decrypt(str(p1_content[k]))

            storage_key = None
            signed_media_url = None
            if media_obj and isinstance(media_obj, dict):
                media_obj = dict(media_obj)
                storage_key = media_obj.get("storage_key") or st.get("storage_key")
                if storage_key:
                    signed_media_url = build_signed_media_url(storage_key, current_user.id)
                    media_obj["storage_key"] = storage_key
                    media_obj["url"] = signed_media_url
                orig_filename = (
                    media_obj.get("original_filename")
                    or st.get("original_filename")
                    or st.get("filename")
                )
            else:
                storage_key = st.get("storage_key")
                if storage_key:
                    signed_media_url = build_signed_media_url(storage_key, current_user.id)
                orig_filename = st.get("original_filename") or st.get("filename")

            media_url = signed_media_url
            loc_tuple = location_map.get(p1.memory_id)
            resolved_loc_name = (
                (loc_tuple[0] if loc_tuple else None)
                or p1_system.get("location")
                or ((p1_entities.get("places") or [None])[0] if isinstance(p1_entities, dict) else None)
            )
            resolved_lat = (loc_tuple[1] if loc_tuple else None) or p1_system.get("latitude")
            resolved_lon = (loc_tuple[2] if loc_tuple else None) or p1_system.get("longitude")
            user_ctx = (
                p1_payload.get("user_context")
                or p1_content.get("user_context")
                or st.get("user_context")
            )

            # Determine clean, rich display text
            media_type = p1_system.get("media_type") or r.media_type
            if media_type == "audio":
                display_text = (
                    p1_content.get("raw_text")
                    or p1_content.get("clean_text")
                    or p1_content.get("summary")
                    or decrypted_raw
                )
            elif media_type == "image":
                display_text = (
                    p1_content.get("description")
                    or p1_content.get("summary")
                    or p1_content.get("clean_text")
                    or user_ctx
                    or decrypted_raw
                )
            else:
                display_text = (
                    p1_content.get("clean_text")
                    or p1_content.get("summary")
                    or decrypted_raw
                )

            if media_obj and isinstance(media_obj, dict):
                p1_payload["media"] = media_obj
            p1_payload["content"] = p1_content

            resolved_gid = str(
                group_id
                or p1_system.get("group_id")
                or r.group_id
                or memory_group_map.get(p1.memory_id, "")
            ) or None
            resolved_gname = group_name_map.get(resolved_gid) if resolved_gid else None

            items.append({
                "id": p1.memory_id or str(r.id),
                "memory_id": p1.memory_id or str(r.id),
                "raw_input_id": str(r.id),
                "phase1_output_id": str(p1.id),
                "media_type": media_type,
                "raw_payload": display_text,
                "structured_payload": st,
                "received_at": r.received_at.isoformat() if r.received_at else None,
                "created_at": p1_system.get("created_at")
                or (r.received_at.isoformat() if r.received_at else None),
                "status": p1.processing_status or r.status,
                "user_context": user_ctx,
                "original_filename": orig_filename,
                "storage_key": storage_key,
                "media_url": media_url,
                "location": resolved_loc_name,
                "latitude": resolved_lat,
                "longitude": resolved_lon,
                "group_id": resolved_gid,
                "group_name": resolved_gname,
                "privacy": r.privacy,
                "owner_id": effective_owner_id,
                "contributor_email": contrib_email,
                "contributor_handle": contrib_handle,
                "contributor": contrib_display,
                "is_owner": is_owner,
                "is_anonymous": is_anon,
                "anonymous_name": anon_name if is_anon else None,
                # Canonical MemoryV1 structure fields
                "system": p1_system,
                "content": p1_content,
                "entities": p1_entities,
                "semantics": p1_semantics,
                "temporal": p1_temporal,
                "processing": p1_processing,
                "media": media_obj,
                "additional_attributes": p1_payload.get("additional_attributes") or [],
                "memory": p1_payload,
            })
        else:
            # Safe fallback for raw inputs without phase1_output
            storage_key = st.get("storage_key")
            media_url = build_signed_media_url(storage_key, current_user.id) if storage_key else None
            orig_filename = st.get("original_filename") or st.get("filename")
            user_ctx = st.get("user_context")

            items.append({
                "id": str(r.id),
                "memory_id": str(r.id),
                "raw_input_id": str(r.id),
                "phase1_output_id": None,
                "media_type": r.media_type,
                "raw_payload": decrypted_raw,
                "structured_payload": st,
                "received_at": r.received_at.isoformat() if r.received_at else None,
                "created_at": r.received_at.isoformat() if r.received_at else None,
                "status": r.status,
                "user_context": user_ctx,
                "original_filename": orig_filename,
                "storage_key": storage_key,
                "media_url": media_url,
                "group_id": group_id or r.group_id,
                "group_name": group_name_map.get(str(group_id or r.group_id)) if (group_id or r.group_id) else None,
                "privacy": r.privacy,
                "owner_id": effective_owner_id,
                "contributor_email": contrib_email,
                "contributor_handle": contrib_handle,
                "contributor": contrib_display,
                "is_owner": is_owner,
                "is_anonymous": is_anon,
                "anonymous_name": anon_name if is_anon else None,
                "system": {
                    "owner_id": effective_owner_id,
                    "is_anonymous": is_anon,
                    "anonymous_name": anon_name if is_anon else None,
                    "group_id": r.group_id,
                    "media_type": r.media_type,
                    "created_at": r.received_at.isoformat() if r.received_at else "",
                    "privacy": r.privacy or "ONLY_ME",
                    "allowed_users": [],
                },
                "content": {
                    "raw_text": decrypted_raw,
                    "clean_text": decrypted_raw,
                    "description": "",
                    "summary": decrypted_raw[:100] if decrypted_raw else "",
                    "user_context": user_ctx,
                },
                "entities": {
                    "people": [],
                    "places": [],
                    "locations": [],
                    "events": [],
                    "organizations": [],
                },
                "semantics": {
                    "topics": [r.media_type.upper()],
                    "activities": [],
                    "sentiment": "unknown",
                    "mood": [],
                },
                "temporal": {
                    "mentioned_dates": [],
                    "inferred_time": None,
                    "time_of_day": None,
                },
                "processing": {
                    "status": r.status,
                    "source_modality": r.media_type,
                    "transcription_required": False,
                    "image_understanding_required": False,
                    "llm_provider": "local",
                    "llm_model": "Qwen",
                    "errors": [r.error_message] if r.error_message else [],
                },
                "media": None,
                "additional_attributes": [],
                "memory": None,
            })

    return {
        "total_count": total_count,
        "items": items,
    }


def get_search_service(
    session: AsyncSession = Depends(get_db_session),
) -> MemorySearchService:
    return MemorySearchService(
        embedding_repo=Phase2EmbeddingRepository(session)
    )


@router.post("/search", response_model=MemorySearchResponse)
async def search_memories(
    request: MemorySearchRequest,
    fastapi_req: Request,
    session: AsyncSession = Depends(get_db_session),
    current_user: UserModel = Depends(get_current_user),
    search_service: MemorySearchService = Depends(get_search_service),
) -> MemorySearchResponse:
    """Semantic dual-vector memory search with grounded LLM answer synthesis."""
    # P0 PRIVACY ISOLATION: Normal semantic search must NEVER return Private Locker records.
    locker_session_valid = False

    return await search_service.search(
        session=session,
        query=request.query,
        top_k=request.top_k,
        user_id=current_user.id,
        content_weight=request.content_weight,
        context_weight=request.context_weight,
        locker_session_valid=locker_session_valid,
        group_id=request.group_id,
        # Phase 3 location parameters
        location_query=request.location_query,
        latitude=request.latitude,
        longitude=request.longitude,
        radius_km=request.radius_km,
        mode=request.mode,
    )


@router.post("/search/nearby", response_model=MemorySearchResponse)
async def search_nearby_memories(
    request: NearbySearchRequest,
    session: AsyncSession = Depends(get_db_session),
    current_user: UserModel = Depends(get_current_user),
    search_service: MemorySearchService = Depends(get_search_service),
) -> MemorySearchResponse:
    """Phase 3: Pure coordinate-based proximity memory search with expanding radius fallback."""
    return await search_service.search_nearby(
        session=session,
        latitude=request.latitude,
        longitude=request.longitude,
        radius_km=request.radius_km,
        user_id=current_user.id,
        limit=request.limit,
    )


@router.post("/{memory_id}/share")
async def share_memory(
    memory_id: str,
    request: ShareMemoryRequest,
    current_user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
):
    """Share personal memory to groups or users."""
    await ShareService.share_memory(
        session=db,
        memory_id=memory_id,
        user_id=current_user.id,
        group_ids=request.group_ids,
        user_ids=request.user_ids,
        can_edit=request.can_edit,
        can_reshare=request.can_reshare,
    )
    return {
        "message": "Memory shared successfully.",
        "memory_id": memory_id,
        "shared_groups": [str(g) for g in request.group_ids],
        "shared_users": request.user_ids,
    }


@router.post("/{memory_id}/revoke")
async def revoke_memory_share(
    memory_id: str,
    request: RevokeMemoryShareRequest,
    current_user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
):
    """Revoke sharing permissions for a memory."""
    await ShareService.revoke_access(
        session=db,
        memory_id=memory_id,
        user_id=current_user.id,
        group_ids=request.group_ids,
        user_ids=request.user_ids,
    )
    return {
        "message": "Memory access revoked successfully.",
        "memory_id": memory_id,
    }


@router.get("/{memory_id}/shares", response_model=MemorySharesResponse)
async def get_memory_shares(
    memory_id: str,
    current_user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
):
    """View current sharing permissions for a memory."""
    return await ShareService.get_memory_shares(
        session=db,
        memory_id=memory_id,
        user_id=current_user.id,
    )


@router.patch("/{memory_id}")
async def update_memory(
    memory_id: str,
    request: MemoryUpdateRequest,
    current_user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Synchronize edits to text, summary, context, or location with PostgreSQL and pgvector."""
    p1 = (
        await db.execute(select(Phase1OutputModel).where(Phase1OutputModel.memory_id == memory_id))
    ).scalars().first()
    if not p1 or getattr(p1, "is_deleted", False):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Memory {memory_id} not found.")

    if not await AuthorizationService.can_edit_memory(db, current_user.id, memory_id, False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to edit this memory.",
        )

    raw_input = None
    if p1.raw_input_id:
        raw_input = (
            await db.execute(select(RawInputModel).where(RawInputModel.id == p1.raw_input_id))
        ).scalars().first()

    payload = dict(p1.payload or {})
    content = dict(payload.get("content") or {})
    is_private = (p1.privacy or "").upper() == Privacy.PRIVATE_LOCKER.value

    if request.text is not None:
        clean_t = request.text.strip()
        if not clean_t:
            raise HTTPException(status_code=400, detail="Memory text cannot be empty.")
        stored_t = locker_crypto.encrypt(clean_t) if is_private else clean_t
        content["clean_text"] = stored_t
        content["raw_text"] = stored_t
        content["description"] = stored_t
        if request.summary is None:
            auto_sum = clean_t if len(clean_t) <= 90 else f"{clean_t[:87].rstrip()}..."
            content["summary"] = locker_crypto.encrypt(auto_sum) if is_private else auto_sum
        if raw_input and raw_input.media_type == "text":
            raw_input.raw_payload = stored_t
            st = dict(raw_input.structured_payload or {})
            st["text"] = clean_t
            raw_input.structured_payload = st

    if request.summary is not None and request.summary.strip():
        clean_s = request.summary.strip()
        content["summary"] = locker_crypto.encrypt(clean_s) if is_private else clean_s

    if request.user_context is not None:
        clean_ctx = request.user_context.strip() or None
        content["user_context"] = clean_ctx
        payload["user_context"] = clean_ctx
        if raw_input:
            st = dict(raw_input.structured_payload or {})
            st["user_context"] = clean_ctx
            raw_input.structured_payload = st

    payload["content"] = content
    p1.payload = payload
    await db.commit()

    loc_name, loc_lat, loc_lon = None, None, None
    if request.location_name is not None or (request.latitude is not None and request.longitude is not None):
        mem_v1 = MemoryV1.model_validate(payload)
        loc_name, loc_lat, loc_lon = await _persist_memory_locations(
            db,
            mem_v1,
            explicit_location=request.location_name,
            explicit_lat=request.latitude,
            explicit_lon=request.longitude,
            replace_existing=True,
        )
        await db.refresh(p1)

    # Re-index Phase 2 dual-vector embeddings so search immediately reflects edited content
    try:
        p1_repo = Phase1OutputRepository(db)
        p2_repo = Phase2EmbeddingRepository(db)
        p2_service = Phase2Service(
            phase1_output_repo=p1_repo,
            phase2_embedding_repo=p2_repo,
            session=db,
        )
        await p2_service.process_phase1_output_id(p1.id)
        await db.commit()
    except Exception as exc:
        logger.warning("[EditMemory] Embedding refresh warning for %s: %s", memory_id, exc)

    final_payload = dict(p1.payload or {})
    final_content = dict(final_payload.get("content") or {})
    for k in ("clean_text", "raw_text", "summary", "description"):
        if final_content.get(k):
            final_content[k] = locker_crypto.decrypt(str(final_content[k]))
    final_payload["content"] = final_content
    media_obj = final_payload.get("media")
    if isinstance(media_obj, dict) and media_obj.get("storage_key"):
        media_obj = dict(media_obj)
        media_obj["url"] = build_signed_media_url(media_obj["storage_key"], current_user.id)
        final_payload["media"] = media_obj

    return {
        "message": "Memory updated successfully",
        "memory_id": memory_id,
        "location": loc_name or (final_payload.get("system") or {}).get("location"),
        "latitude": loc_lat or (final_payload.get("system") or {}).get("latitude"),
        "longitude": loc_lon or (final_payload.get("system") or {}).get("longitude"),
        "memory": final_payload,
    }


@router.delete("/{memory_id}")
async def delete_memory(
    memory_id: str,
    current_user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
):
    """Secure contributor-only memory deletion synchronized across DB, embeddings, locations, and media storage."""
    stmt = select(Phase1OutputModel).where(Phase1OutputModel.memory_id == memory_id)
    p1 = (await db.execute(stmt)).scalars().first()

    raw_input = None
    if p1:
        if p1.owner_id != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the original contributor can delete this memory.",
            )
        if p1.raw_input_id:
            raw_input = (
                await db.execute(select(RawInputModel).where(RawInputModel.id == p1.raw_input_id))
            ).scalars().first()
    else:
        try:
            raw_uuid = uuid.UUID(memory_id)
            raw_input = (
                await db.execute(select(RawInputModel).where(RawInputModel.id == raw_uuid))
            ).scalars().first()
        except (ValueError, TypeError):
            raw_input = None

        if not raw_input:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Memory {memory_id} not found.",
            )

        if raw_input.owner_id != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the original contributor can delete this memory.",
            )

    now = datetime.now(timezone.utc)
    target_memory_id = p1.memory_id if p1 else memory_id
    storage_key_to_check = None

    if p1:
        p1.is_deleted = True
        p1.deleted_at = now
        if isinstance(p1.payload, dict) and isinstance(p1.payload.get("media"), dict):
            storage_key_to_check = p1.payload["media"].get("storage_key")
        await db.execute(
            delete(Phase2EmbeddingModel).where(
                or_(
                    Phase2EmbeddingModel.phase1_output_id == p1.id,
                    Phase2EmbeddingModel.memory_id == target_memory_id,
                )
            )
        )
    if raw_input:
        raw_input.is_deleted = True
        raw_input.deleted_at = now
        if not storage_key_to_check and isinstance(raw_input.structured_payload, dict):
            storage_key_to_check = raw_input.structured_payload.get("storage_key")

    # Remove group associations, user shares, and location links
    await db.execute(delete(MemoryGroupAccessModel).where(MemoryGroupAccessModel.memory_id == target_memory_id))
    await db.execute(delete(GroupFeedReferenceModel).where(GroupFeedReferenceModel.memory_id == target_memory_id))
    await db.execute(delete(MemoryUserAccessModel).where(MemoryUserAccessModel.memory_id == target_memory_id))
    await db.execute(delete(MemoryLocationModel).where(MemoryLocationModel.memory_id == target_memory_id))
    await db.commit()

    # Clean up unreferenced media file on disk if no other active raw_input references it
    if storage_key_to_check:
        try:
            dialect_name = db.bind.dialect.name if db.bind else ""
            still_used = False
            if dialect_name == "postgresql":
                from sqlalchemy import text as _sql_text
                ref_cnt = (
                    await db.execute(
                        select(func.count(RawInputModel.id)).where(
                            and_(
                                RawInputModel.is_deleted == False,  # noqa: E712
                                _sql_text("structured_payload->>'storage_key' = :k").bindparams(k=storage_key_to_check),
                            )
                        )
                    )
                ).scalar() or 0
                still_used = ref_cnt > 0
            if not still_used:
                FileStorage().delete_file(storage_key_to_check)
        except Exception as cleanup_exc:
            logger.warning("Media file cleanup warning for %s: %s", storage_key_to_check, cleanup_exc)

    return {
        "message": "Memory deleted successfully",
        "memory_id": memory_id,
    }

