import hashlib
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from passlib.context import CryptContext
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database.models.user import UserModel, UserSessionModel

pwd_context = CryptContext(schemes=["argon2"], deprecated="auto")

RESERVED_HANDLES = {
    "admin",
    "administrator",
    "root",
    "mindmesh",
    "system",
    "support",
    "moderator",
    "mod",
    "help",
    "api",
    "auth",
    "null",
    "undefined",
    "guest",
    "security",
    "locker",
    "vault",
}

USERNAME_REGEX = re.compile(r"^[a-zA-Z0-9_]{3,30}$")


def validate_username_handle(handle: str) -> str:
    """Validates and normalizes a unique MindMesh username handle."""
    if not handle or not isinstance(handle, str):
        raise ValueError("Username is required.")
    clean = handle.strip()
    if clean.startswith("@"):
        clean = clean[1:]
    if len(clean) < 3:
        raise ValueError("Username must be at least 3 characters long.")
    if len(clean) > 30:
        raise ValueError("Username must not exceed 30 characters.")
    if not USERNAME_REGEX.match(clean):
        raise ValueError("Username may only contain letters, numbers, and underscores.")
    if clean.lower() in RESERVED_HANDLES:
        raise ValueError(f"Username '{clean}' is reserved and cannot be claimed.")
    return clean.lower()


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return pwd_context.verify(plain_password, hashed_password)
    except Exception:
        return False


def get_password_hash(password: str) -> str:
    return pwd_context.hash(password)


def get_token_hash(token: str) -> str:
    """Hashes a raw token for storage/lookup."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class AuthService:
    hash_password = staticmethod(get_password_hash)
    verify_password = staticmethod(verify_password)

    def __init__(self, db: AsyncSession):
        self.db = db

    async def is_username_available(self, handle: str, exclude_user_id: str | None = None) -> bool:
        """Check if a username handle is available (case-insensitive)."""
        try:
            clean = validate_username_handle(handle)
        except ValueError:
            return False

        stmt = select(UserModel).where(
            or_(
                func.lower(UserModel.handle) == clean,
                func.lower(UserModel.username) == clean,
            )
        )
        if exclude_user_id:
            stmt = stmt.where(UserModel.id != exclude_user_id)
        res = await self.db.execute(stmt)
        return res.scalar_one_or_none() is None

    async def register_user(
        self,
        username: str,
        password: str,
        email: str | None = None,
        handle: str | None = None,
    ) -> UserModel:
        """Register a new user with required unique username handle and optional email."""
        clean_handle: str | None = None
        if handle:
            clean_handle = validate_username_handle(handle)
            if not await self.is_username_available(clean_handle):
                raise ValueError(f"Username @{clean_handle} is already taken.")
        elif username and "@" not in username:
            clean_handle = validate_username_handle(username)
            if not await self.is_username_available(clean_handle):
                raise ValueError(f"Username @{clean_handle} is already taken.")

        # Email resolution
        resolved_email: str | None = None
        if email:
            resolved_email = email.strip().lower()
        elif username and "@" in username:
            resolved_email = username.strip().lower()

        # Check existing username/email collision
        stmt = select(UserModel).where(
            or_(
                func.lower(UserModel.username) == username.strip().lower(),
                func.lower(UserModel.handle) == (clean_handle or ""),
                func.lower(UserModel.email) == (resolved_email or ""),
            )
        )
        result = await self.db.execute(stmt)
        if result.scalar_one_or_none():
            raise ValueError(f"An account with this username or email already exists.")

        new_user = UserModel(
            id=str(uuid.uuid4()),
            username=username.strip(),
            handle=clean_handle,
            email=resolved_email,
            password_hash=get_password_hash(password),
            username_changed_at=None,
        )
        self.db.add(new_user)
        await self.db.commit()
        await self.db.refresh(new_user)
        return new_user

    async def authenticate_user(self, login_identifier: str, password: str) -> UserModel | None:
        """Verify user across username, handle, or email."""
        clean_id = login_identifier.strip().lower()
        clean_handle = clean_id[1:] if clean_id.startswith("@") else clean_id

        stmt = select(UserModel).where(
            or_(
                func.lower(UserModel.username) == clean_id,
                func.lower(UserModel.handle) == clean_handle,
                func.lower(UserModel.email) == clean_id,
            )
        )
        result = await self.db.execute(stmt)
        user = result.scalar_one_or_none()
        if not user:
            return None
        if not verify_password(password, user.password_hash):
            return None
        return user

    async def update_username(self, user_id: str, new_handle: str) -> dict:
        """Update username handle enforcing 30-day server-side cooldown."""
        clean = validate_username_handle(new_handle)
        
        stmt = select(UserModel).where(UserModel.id == user_id)
        res = await self.db.execute(stmt)
        user = res.scalar_one_or_none()
        if not user:
            raise ValueError("User not found.")

        # If unchanged
        if user.handle and user.handle.lower() == clean:
            return await self.get_username_status(user_id)

        # Check availability against other accounts
        if not await self.is_username_available(clean, exclude_user_id=user_id):
            raise ValueError(f"Username @{clean} is already taken.")

        now = datetime.now(timezone.utc)

        # Enforce 30-day cooldown if already changed previously
        if user.username_changed_at is not None:
            last_changed = user.username_changed_at
            if last_changed.tzinfo is None:
                last_changed = last_changed.replace(tzinfo=timezone.utc)
            cooldown_end = last_changed + timedelta(days=30)
            if now < cooldown_end:
                days_left = max(1, (cooldown_end - now).days)
                raise ValueError(
                    f"Username can only be changed once every 30 days. "
                    f"You can change your username again in {days_left} day(s) on {cooldown_end.strftime('%Y-%m-%d')}."
                )

        # Apply update
        user.handle = clean
        user.username_changed_at = now
        await self.db.commit()
        await self.db.refresh(user)

        return await self.get_username_status(user_id)

    async def get_username_status(self, user_id: str) -> dict:
        """Get username configuration, current handle, and 30-day cooldown eligibility."""
        stmt = select(UserModel).where(UserModel.id == user_id)
        res = await self.db.execute(stmt)
        user = res.scalar_one_or_none()
        if not user:
            raise ValueError("User not found.")

        now = datetime.now(timezone.utc)
        can_change = True
        next_eligible: str | None = None

        if user.username_changed_at is not None:
            last_changed = user.username_changed_at
            if last_changed.tzinfo is None:
                last_changed = last_changed.replace(tzinfo=timezone.utc)
            cooldown_end = last_changed + timedelta(days=30)
            if now < cooldown_end:
                can_change = False
                next_eligible = cooldown_end.isoformat()

        return {
            "user_id": user.id,
            "username": user.handle or user.username,
            "handle": user.handle,
            "display_handle": f"@{user.handle}" if user.handle else None,
            "email": user.email or (user.username if "@" in user.username else None),
            "last_changed_at": user.username_changed_at.isoformat() if user.username_changed_at else None,
            "next_eligible_change_at": next_eligible,
            "can_change": can_change,
        }

    async def create_session(self, user_id: str) -> tuple[str, UserSessionModel]:
        """Creates a session and returns (raw_token, session_model)."""
        raw_token = secrets.token_urlsafe(32)
        token_hash = get_token_hash(raw_token)

        expires_at = datetime.now(timezone.utc) + timedelta(days=settings.user_session_timeout_days)
        
        session = UserSessionModel(
            token_hash=token_hash,
            user_id=user_id,
            expires_at=expires_at,
            revoked=False
        )
        self.db.add(session)
        await self.db.commit()
        await self.db.refresh(session)
        return raw_token, session

    async def get_active_user_from_token(self, raw_token: str) -> UserModel | None:
        """Validates a raw token and returns the user if valid."""
        token_hash = get_token_hash(raw_token)
        
        stmt = select(UserSessionModel).where(
            UserSessionModel.token_hash == token_hash,
            UserSessionModel.revoked == False,
            UserSessionModel.expires_at > datetime.now(timezone.utc)
        )
        result = await self.db.execute(stmt)
        session = result.scalar_one_or_none()
        
        if not session:
            return None
            
        user_stmt = select(UserModel).where(UserModel.id == session.user_id)
        user_res = await self.db.execute(user_stmt)
        return user_res.scalar_one_or_none()

    async def revoke_session(self, raw_token: str) -> None:
        """Revokes a session given the raw token."""
        token_hash = get_token_hash(raw_token)
        stmt = select(UserSessionModel).where(UserSessionModel.token_hash == token_hash)
        result = await self.db.execute(stmt)
        session = result.scalar_one_or_none()
        
        if session:
            session.revoked = True
            await self.db.commit()
