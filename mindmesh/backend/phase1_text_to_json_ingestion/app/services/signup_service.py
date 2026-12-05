import asyncio
import hashlib
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models.user import SignupVerificationOtpModel, UserModel, UserSessionModel
from app.services.auth_service import AuthService, get_password_hash, get_token_hash, validate_username_handle
from app.services.email_service import EmailService
from app.config import settings


def hash_signup_otp(email: str, otp: str) -> str:
    """Hashes a 6-digit signup OTP combined with the normalized email as salt."""
    salt = "mindmesh_signup_otp_salt_2026"
    return hashlib.sha256(f"{salt}:{email.lower()}:{otp}".encode("utf-8")).hexdigest()


def validate_signup_password_strength(password: str) -> None:
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters long.")
    if not re.search(r"[A-Za-z]", password):
        raise ValueError("Password must contain at least one letter.")
    if not re.search(r"\d", password):
        raise ValueError("Password must contain at least one number.")


class SignupService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def request_signup_otp(
        self,
        email: str,
        username: str,
        password: str,
        handle: str | None = None,
    ) -> dict:
        """Initiates the mandatory signup email verification flow."""
        if not email or "@" not in email:
            raise ValueError("A valid email address is required.")
        normalized_email = email.strip().lower()

        # Validate password strength
        validate_signup_password_strength(password)

        # Validate handle / username format
        clean_handle: str | None = None
        if handle:
            clean_handle = validate_username_handle(handle)
        elif username and "@" not in username:
            clean_handle = validate_username_handle(username)

        # Check existing user account collision
        auth_svc = AuthService(self.db)
        if clean_handle and not await auth_svc.is_username_available(clean_handle):
            raise ValueError(f"Username @{clean_handle} is already taken.")

        existing_user_stmt = select(UserModel).where(
            or_(
                func.lower(UserModel.email) == normalized_email,
                func.lower(UserModel.username) == normalized_email,
                func.lower(UserModel.username) == username.strip().lower(),
                func.lower(UserModel.handle) == (clean_handle or ""),
            )
        )
        existing_res = await self.db.execute(existing_user_stmt)
        if existing_res.scalar_one_or_none():
            raise ValueError("An account with this email or username already exists.")

        now = datetime.now(timezone.utc)

        # Check resend cooldown (60 seconds)
        recent_cutoff = now - timedelta(seconds=60)
        cooldown_stmt = select(SignupVerificationOtpModel).where(
            func.lower(SignupVerificationOtpModel.email) == normalized_email,
            SignupVerificationOtpModel.created_at > recent_cutoff,
            SignupVerificationOtpModel.verified == False,
        )
        recent_res = await self.db.execute(cooldown_stmt)
        if recent_res.scalar_one_or_none():
            raise ValueError("Please wait 60 seconds before requesting another verification code.")

        # Cryptographically secure 6-digit OTP
        otp_int = secrets.randbelow(900000) + 100000
        otp_str = str(otp_int)

        # Hash credentials for safe pending persistence
        otp_hash = hash_signup_otp(normalized_email, otp_str)
        password_hash = get_password_hash(password)

        # Clean up any stale unverified signup records for this email
        stale_stmt = select(SignupVerificationOtpModel).where(
            func.lower(SignupVerificationOtpModel.email) == normalized_email,
            SignupVerificationOtpModel.verified == False,
        )
        stale_res = await self.db.execute(stale_stmt)
        for stale in stale_res.scalars().all():
            await self.db.delete(stale)

        otp_record = SignupVerificationOtpModel(
            id=str(uuid.uuid4()),
            email=normalized_email,
            username=username.strip(),
            handle=clean_handle,
            password_hash=password_hash,
            otp_hash=otp_hash,
            attempts=0,
            verified=False,
            expires_at=now + timedelta(minutes=5),
            resend_available_at=now + timedelta(seconds=60),
            created_at=now,
        )
        self.db.add(otp_record)
        await self.db.commit()

        # Send branded email via Gmail SMTP
        delivered = await EmailService.send_signup_otp_email(normalized_email, otp_str)
        if not delivered:
            raise ValueError(
                "Failed to deliver verification code email. Please verify your email address or try again."
            )

        return {
            "message": "A 6-digit verification code has been sent to your email.",
            "email": normalized_email,
            "expires_in_seconds": 300,
        }

    async def verify_signup_otp(self, email: str, otp: str, invite_token: str | None = None) -> tuple[str, UserModel]:
        """Verifies OTP, activates account atomically, and creates initial session."""
        normalized_email = email.strip().lower()
        now = datetime.now(timezone.utc)

        stmt = (
            select(SignupVerificationOtpModel)
            .where(
                func.lower(SignupVerificationOtpModel.email) == normalized_email,
                SignupVerificationOtpModel.verified == False,
                SignupVerificationOtpModel.expires_at > now,
            )
            .order_by(SignupVerificationOtpModel.created_at.desc())
        )
        result = await self.db.execute(stmt)
        record = result.scalars().first()

        if not record or record.attempts >= 5:
            raise ValueError("Verification code is invalid or has expired. Please request a new code.")

        expected_hash = hash_signup_otp(normalized_email, otp.strip())
        if record.otp_hash != expected_hash:
            record.attempts += 1
            await self.db.commit()
            remaining = max(0, 5 - record.attempts)
            if remaining == 0:
                raise ValueError("Too many failed attempts. This code is now invalid. Request a new code.")
            raise ValueError(f"Invalid verification code. {remaining} attempt(s) remaining.")

        # Mark OTP as verified
        record.verified = True

        # Re-check user availability before final creation
        auth_svc = AuthService(self.db)
        if record.handle and not await auth_svc.is_username_available(record.handle):
            raise ValueError(f"Username @{record.handle} was claimed while verifying.")

        # Create active verified user
        new_user = UserModel(
            id=str(uuid.uuid4()),
            username=record.username,
            handle=record.handle,
            email=record.email,
            password_hash=record.password_hash,
            is_verified=True,
            username_changed_at=None,
        )
        self.db.add(new_user)
        await self.db.flush()

        # Create authenticated session
        raw_token, session = await auth_svc.create_session(new_user.id)

        # Delete pending signup record
        await self.db.delete(record)
        await self.db.commit()
        await self.db.refresh(new_user)

        # If invite token was supplied, auto-join the invited group
        if invite_token and invite_token.strip():
            try:
                from app.services.group_service import GroupService
                await GroupService.accept_invitation(self.db, invite_token.strip(), new_user.id)
            except Exception:
                # Do not block registration if invite acceptance had an issue
                pass

        return raw_token, new_user

    async def resend_signup_otp(self, email: str) -> dict:
        """Resends signup verification OTP respecting 60-second cooldown."""
        normalized_email = email.strip().lower()
        now = datetime.now(timezone.utc)

        stmt = (
            select(SignupVerificationOtpModel)
            .where(
                func.lower(SignupVerificationOtpModel.email) == normalized_email,
                SignupVerificationOtpModel.verified == False,
            )
            .order_by(SignupVerificationOtpModel.created_at.desc())
        )
        result = await self.db.execute(stmt)
        record = result.scalars().first()

        if not record:
            raise ValueError("No pending registration found for this email. Please sign up again.")

        if now < record.resend_available_at:
            wait_secs = max(1, int((record.resend_available_at - now).total_seconds()))
            raise ValueError(f"Please wait {wait_secs} second(s) before requesting another verification code.")

        otp_int = secrets.randbelow(900000) + 100000
        otp_str = str(otp_int)

        record.otp_hash = hash_signup_otp(normalized_email, otp_str)
        record.attempts = 0
        record.expires_at = now + timedelta(minutes=5)
        record.resend_available_at = now + timedelta(seconds=60)
        await self.db.commit()

        delivered = await EmailService.send_signup_otp_email(normalized_email, otp_str)
        if not delivered:
            raise ValueError(
                "Failed to deliver verification code email. Please verify your email address or try again."
            )

        return {
            "message": "A new 6-digit verification code has been sent to your email.",
            "email": normalized_email,
            "expires_in_seconds": 300,
        }
