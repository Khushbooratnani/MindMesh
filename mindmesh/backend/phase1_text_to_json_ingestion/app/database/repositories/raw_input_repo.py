import uuid
from typing import Any
from sqlalchemy import and_, or_, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models.raw_input import RawInputModel
from app.database.models.phase1_output import Phase1OutputModel
from app.database.models.groups import GroupMemberModel, GroupModel, MemoryGroupAccessModel
from app.database.repositories.base import BaseRepository


class RawInputRepository(BaseRepository[RawInputModel]):
    """Data access repository for raw_inputs table."""

    async def create(
        self,
        media_type: str,
        raw_payload: str,
        structured_payload: dict[str, Any] | None = None,
        client_id: str = "U_DEVELOPMENT",
        owner_id: str = "U_DEVELOPMENT",
        privacy: str = "ONLY_ME",
        group_id: str | None = None,
        status: str = "received",
        input_id: uuid.UUID | None = None,
        is_anonymous: bool = False,
        anonymous_name: str | None = None,
    ) -> RawInputModel:
        """Persist a new raw input with exact text preservation."""
        record = RawInputModel(
            id=input_id or uuid.uuid4(),
            media_type=media_type,
            raw_payload=raw_payload,
            structured_payload=structured_payload,
            client_id=client_id,
            owner_id=owner_id,
            privacy=privacy,
            group_id=group_id,
            status=status,
            is_anonymous=is_anonymous,
            anonymous_name=anonymous_name,
        )
        self.session.add(record)
        await self.session.flush()
        return record

    async def get_by_id(self, input_id: uuid.UUID | str) -> RawInputModel | None:
        """Retrieve raw input record by primary key."""
        target_id = input_id if isinstance(input_id, uuid.UUID) else uuid.UUID(str(input_id))
        result = await self.session.execute(
            select(RawInputModel).where(RawInputModel.id == target_id)
        )
        return result.scalar_one_or_none()

    async def update_status(
        self,
        input_id: uuid.UUID | str,
        status: str,
        error_message: str | None = None,
    ) -> RawInputModel | None:
        """Update processing status and optional error message."""
        record = await self.get_by_id(input_id)
        if record is not None:
            record.status = status
            if error_message is not None:
                record.error_message = error_message
            await self.session.flush()
        return record

    async def mark_completed(self, input_id: uuid.UUID | str) -> RawInputModel | None:
        """Mark raw input status as completed."""
        return await self.update_status(input_id, status="completed")

    async def mark_failed(
        self,
        input_id: uuid.UUID | str,
        error_message: str,
    ) -> RawInputModel | None:
        """Mark raw input status as failed with error details."""
        return await self.update_status(
            input_id,
            status="failed",
            error_message=error_message,
        )

    async def _get_active_group_id_strings(self, user_id: str) -> list[str]:
        """Return stringified UUIDs of all non-archived groups where user_id is an active member."""
        stmt = (
            select(GroupMemberModel.group_id)
            .join(GroupModel, GroupModel.id == GroupMemberModel.group_id)
            .where(
                and_(
                    GroupMemberModel.user_id == user_id,
                    GroupModel.is_archived == False,
                )
            )
        )
        res = await self.session.execute(stmt)
        return [str(gid) for gid in res.scalars().all()]

    def _build_joined_groups_feed_condition(
        self,
        user_id: str,
        joined_group_ids: list[str],
        joined_group_uuids: list[uuid.UUID],
    ):
        """Construct the membership + personal feed filter excluding PRIVATE_LOCKER, PUBLIC, and deleted records."""
        personal_cond = and_(
            RawInputModel.owner_id == user_id,
            RawInputModel.privacy == "ONLY_ME",
            or_(RawInputModel.group_id.is_(None), RawInputModel.group_id == ""),
        )

        or_branches = [personal_cond]
        if joined_group_ids and joined_group_uuids:
            group_shared_subq = (
                select(1)
                .select_from(Phase1OutputModel)
                .join(MemoryGroupAccessModel, MemoryGroupAccessModel.memory_id == Phase1OutputModel.memory_id)
                .where(
                    and_(
                        Phase1OutputModel.raw_input_id == RawInputModel.id,
                        Phase1OutputModel.is_deleted == False,
                        Phase1OutputModel.privacy != "PRIVATE_LOCKER",
                        Phase1OutputModel.privacy != "PUBLIC",
                        MemoryGroupAccessModel.group_id.in_(joined_group_uuids),
                    )
                )
            )
            or_branches.append(RawInputModel.group_id.in_(joined_group_ids))
            or_branches.append(exists(group_shared_subq))

        return and_(
            RawInputModel.privacy != "PRIVATE_LOCKER",
            RawInputModel.privacy != "PUBLIC",
            RawInputModel.is_deleted == False,
            or_(*or_branches),
        )

    async def get_feed(
        self,
        user_id: str = "U_DEVELOPMENT",
        limit: int = 200,
        offset: int = 0,
        include_private: bool = False,
    ) -> list[RawInputModel]:
        """Retrieve authorized group & personal memories ordered by received_at DESC for user's Main Feed."""
        from sqlalchemy.orm import selectinload

        joined_group_ids = await self._get_active_group_id_strings(user_id)
        joined_group_uuids = [uuid.UUID(gid) for gid in joined_group_ids]
        condition = self._build_joined_groups_feed_condition(user_id, joined_group_ids, joined_group_uuids)

        stmt = (
            select(RawInputModel)
            .options(selectinload(RawInputModel.phase1_outputs))
            .where(condition)
            .order_by(RawInputModel.received_at.desc())
            .offset(offset)
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_private_locker_memories(
        self,
        user_id: str,
        limit: int = 200,
        offset: int = 0,
    ) -> list[RawInputModel]:
        """Retrieve only private locker memories belonging to the authenticated locker owner."""
        stmt = (
            select(RawInputModel)
            .where(RawInputModel.owner_id == user_id)
            .where(RawInputModel.privacy == "PRIVATE_LOCKER")
            .where(RawInputModel.is_deleted == False)
            .order_by(RawInputModel.received_at.desc())
            .offset(offset)
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_total_count(self, user_id: str = "U_DEVELOPMENT", include_private: bool = False) -> int:
        """Count total authorized group & personal memories in user's personalized Main Feed."""
        joined_group_ids = await self._get_active_group_id_strings(user_id)
        joined_group_uuids = [uuid.UUID(gid) for gid in joined_group_ids]
        condition = self._build_joined_groups_feed_condition(user_id, joined_group_ids, joined_group_uuids)

        stmt = (
            select(func.count(RawInputModel.id))
            .where(condition)
        )
        result = await self.session.execute(stmt)
        return result.scalar() or 0
