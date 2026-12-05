import asyncio
from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI, Request, Depends, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes.auth import router as auth_router
from app.api.routes.locker import router as locker_router
from app.api.routes.media import router as media_router
from app.api.routes.memories import router as memories_router
from app.api.routes.groups import router as groups_router
from app.api.routes.comments import router as comments_router
from app.api.routes.inbox import router as inbox_router
from app.api.routes.conversations import router as conversations_router
from app.api.routes.private_cloud import router as private_cloud_router
from app.local_first.routes import auth_router as local_first_auth_router, ai_router as local_first_ai_router
from app.config import settings
from app.database.connection.session import close_db_engine
from app.database.models.user import UserModel
from app.api.dependencies.auth import get_current_user
from app.core.errors import IngestionError
from app.core.logging import configure_logging

configure_logging()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    def _warm_embeddings() -> None:
        if not settings.embedding_force_mock:
            from app.services.embedding_service import BGEModelSingleton
            BGEModelSingleton.get_model(settings.embedding_model, settings.embedding_model_path)

    warm_task = asyncio.create_task(asyncio.to_thread(_warm_embeddings))
    try:
        yield
    finally:
        if not warm_task.done():
            warm_task.cancel()
        await close_db_engine()


app = FastAPI(title="Mind Mesh Memory Ingestion API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"https?://.*",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=[
        "X-Raw-Input-Id",
        "X-Phase1-Output-Id",
        "X-Locker-Token",
        "Accept-Ranges",
        "Content-Range",
        "Content-Length",
    ],
)

async def verify_local_first_access(current_user: UserModel = Depends(get_current_user)):
    """
    Server-enforced access gate for experimental Package B routes:
    1. Global feature flag must be enabled.
    2. Server-side allowlist check:
       - If settings.local_first_test_user_allowlist contains specific entries (not ["*"]),
         the authenticated user ID, username, or email must match.
       - If empty or ["*"], all authenticated users are authorized for Private Locker services.
    """
    if not getattr(settings, "enable_local_first_locker", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Local-First Private Locker feature is disabled by default.",
        )
    allowlist = getattr(settings, "local_first_test_user_allowlist", [])
    if allowlist and "*" not in allowlist:
        user_matches = (
            current_user.id in allowlist
            or current_user.username in allowlist
            or (getattr(current_user, "email", None) and current_user.email in allowlist)
        )
        if not user_matches:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User is not authorized for experimental Local-First Private Locker features.",
            )

app.include_router(auth_router)
app.include_router(locker_router)
app.include_router(memories_router)
app.include_router(media_router)
app.include_router(groups_router)
app.include_router(comments_router)
app.include_router(inbox_router)
app.include_router(conversations_router)
app.include_router(private_cloud_router)
app.include_router(local_first_auth_router, dependencies=[Depends(verify_local_first_access)])
app.include_router(local_first_ai_router, dependencies=[Depends(verify_local_first_access)])


@app.exception_handler(IngestionError)
async def ingestion_error_handler(
    request: Request,
    exc: IngestionError,
) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": exc.code,
                "message": exc.message,
            }
        },
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(
    request: Request,
    exc: Exception,
) -> JSONResponse:
    logger.exception("Unhandled server exception on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "Internal server error. Please try again."},
    )


@app.get("/health")
async def health() -> JSONResponse:
    from sqlalchemy import text
    from app.database.connection.session import get_session_maker
    from app.local_first.cloud_database import get_private_cloud_session_maker

    async def _probe_main_db() -> bool:
        session_maker = get_session_maker()
        async with session_maker() as session:
            await session.execute(text("SELECT 1"))
        return True

    async def _probe_cloud_db() -> bool:
        cloud_maker = get_private_cloud_session_maker()
        async with cloud_maker() as session:
            await session.execute(text("SELECT 1"))
        return True

    db_ok = False
    cloud_db_ok = False
    try:
        db_ok = await asyncio.wait_for(_probe_main_db(), timeout=3.0)
    except Exception:
        db_ok = False

    try:
        cloud_db_ok = await asyncio.wait_for(_probe_cloud_db(), timeout=3.0)
    except Exception:
        cloud_db_ok = False

    if not db_ok:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "status": "degraded",
                "api": "ok",
                "database": "disconnected",
                "private_cloud_database": "connected" if cloud_db_ok else "disconnected",
            },
        )
    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content={
            "status": "ok",
            "api": "ok",
            "database": "connected",
            "private_cloud_database": "connected" if cloud_db_ok else "disconnected",
        },
    )
