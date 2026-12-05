import os
from collections.abc import AsyncGenerator
from typing import Optional

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.local_first.cloud_models import PrivateCloudBase

PRIVATE_CLOUD_DATABASE_URL = os.getenv(
    "PRIVATE_CLOUD_DATABASE_URL",
    getattr(settings, "private_cloud_database_url", None)
    or "postgresql+asyncpg://coeai@localhost:5432/mindmesh_private_cloud",
)

_cloud_engine: Optional[AsyncEngine] = None
_cloud_session_maker: Optional[async_sessionmaker[AsyncSession]] = None


def get_private_cloud_engine() -> AsyncEngine:
    global _cloud_engine
    if _cloud_engine is None:
        is_sqlite = "sqlite" in PRIVATE_CLOUD_DATABASE_URL
        if is_sqlite:
            _cloud_engine = create_async_engine(
                PRIVATE_CLOUD_DATABASE_URL,
                connect_args={"check_same_thread": False},
                poolclass=StaticPool,
                echo=False,
            )
        else:
            _cloud_engine = create_async_engine(
                PRIVATE_CLOUD_DATABASE_URL,
                pool_size=3,
                max_overflow=5,
                pool_pre_ping=True,
                pool_recycle=300,
                pool_timeout=15,
                connect_args={
                    "timeout": 10,
                    "command_timeout": 30,
                    "server_settings": {"idle_in_transaction_session_timeout": "60000"},
                },
                echo=False,
            )
    return _cloud_engine


def get_private_cloud_session_maker() -> async_sessionmaker[AsyncSession]:
    global _cloud_session_maker
    if _cloud_session_maker is None:
        engine = get_private_cloud_engine()
        _cloud_session_maker = async_sessionmaker(
            bind=engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )
    return _cloud_session_maker


async def init_private_cloud_db() -> None:
    """Initialize schema for the separate encrypted cloud database."""
    engine = get_private_cloud_engine()
    async with engine.begin() as conn:
        await conn.run_sync(PrivateCloudBase.metadata.create_all)


async def get_private_cloud_session() -> AsyncGenerator[AsyncSession, None]:
    """Dependency for injecting an isolated private cloud DB session."""
    session_maker = get_private_cloud_session_maker()
    async with session_maker() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()
