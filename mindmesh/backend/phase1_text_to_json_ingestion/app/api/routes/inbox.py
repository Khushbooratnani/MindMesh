import uuid
from typing import Any, Dict, List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.auth import get_strictly_authenticated_user as get_current_user
from app.database.connection.session import get_db_session
from app.database.models.user import UserModel
from app.schemas.group import GroupMemberResponse
from app.services.group_service import GroupService

router = APIRouter(prefix="/api/v1/inbox", tags=["inbox"])


@router.get("/invitations", response_model=List[Dict[str, Any]])
async def get_my_inbox_invitations(
    current_user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> List[Dict[str, Any]]:
    """List pending group invitations delivered to the authenticated user's Inbox."""
    return await GroupService.get_inbox_invitations(
        session=db,
        user_id=current_user.id,
        user_email=current_user.email,
    )


@router.get("/unread-count")
async def get_my_inbox_unread_count(
    current_user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> Dict[str, int]:
    """Get count of pending invitations awaiting action in the user's Inbox."""
    count = await GroupService.get_inbox_unread_count(
        session=db,
        user_id=current_user.id,
        user_email=current_user.email,
    )
    return {"unread_count": count}


@router.post("/invitations/{invitation_id}/accept", response_model=GroupMemberResponse)
async def accept_inbox_invitation(
    invitation_id: uuid.UUID,
    current_user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> GroupMemberResponse:
    """Accept a pending group invitation from the user's Inbox."""
    member = await GroupService.accept_inbox_invitation(
        session=db,
        invitation_id=invitation_id,
        current_user_id=current_user.id,
        current_user_email=current_user.email,
    )
    return GroupMemberResponse(
        group_id=member.group_id,
        user_id=member.user_id,
        role=member.role,
        joined_at=member.joined_at,
    )


@router.post("/invitations/{invitation_id}/decline")
async def decline_inbox_invitation(
    invitation_id: uuid.UUID,
    current_user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> Dict[str, str]:
    """Decline a pending group invitation from the user's Inbox."""
    await GroupService.decline_inbox_invitation(
        session=db,
        invitation_id=invitation_id,
        current_user_id=current_user.id,
        current_user_email=current_user.email,
    )
    return {"message": "Invitation declined."}
