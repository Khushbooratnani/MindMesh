import asyncio
import hashlib
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models.user import UserModel, UserSessionModel, PasswordResetOtpModel
from app.services.auth_service import get_password_hash
from app.services.email_service import EmailService


def hash_otp(email: str, otp: str) -> str:
    """Hashes a 6-digit OTP combined with the normalized email as salt."""
    salt = "mindmesh_otp_salt_2026"
    return hashlib.sha256(f"{salt}:{email.lower()}:{otp}".encode("utf-8")).hexdigest()


def hash_reset_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def validate_password_strength(password: str) -> None:
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters long.")
    if not re.search(r"[A-Za-z]", password):
        raise ValueError("Password must contain at least one letter.")
    if not re.search(r"\d", password):
        raise ValueError("Password must contain at least one number.")


class PasswordResetService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def request_otp(self, email: str) -> dict:
        normalized_email = email.strip().lower()
        now = datetime.now(timezone.utc)

        # 1. Lookup account in UserModel - only registered eligible accounts receive OTPs
        user_stmt = select(UserModel).where(func.lower(UserModel.username) == normalized_email)
        user_res = await self.db.execute(user_stmt)
        user = user_res.scalars().first()

        # If user does not exist, simulate timing and return generic response
        # Invariant: Never send OTPs or create DB reset credentials for non-existent accounts
        if not user:
            # Timing equalisation delay
            await asyncio.sleep(0.08)
            return {
                "message": "If an eligible account exists with this email, a verification code will be sent.",
                "expires_in_seconds": 300,
            }

        # 2. Check resend cooldown (60 seconds)
        recent_cutoff = now - timedelta(seconds=60)
        cooldown_stmt = select(PasswordResetOtpModel).where(
            PasswordResetOtpModel.email == normalized_email,
            PasswordResetOtpModel.created_at > recent_cutoff,
            PasswordResetOtpModel.used == False,
        )
        recent_res = await self.db.execute(cooldown_stmt)
        if recent_res.scalar_one_or_none():
            raise ValueError("Please wait 60 seconds before requesting another verification code.")

        # 3. Cryptographically secure 6-digit OTP
        otp_int = secrets.randbelow(900000) + 100000
        otp_str = str(otp_int)

        otp_record = PasswordResetOtpModel(
            id=str(uuid.uuid4()),
            email=normalized_email,
            otp_hash=hash_otp(normalized_email, otp_str),
            attempts=0,
            verified=False,
            used=False,
            expires_at=now + timedelta(minutes=5),
            created_at=now,
        )
        self.db.add(otp_record)
        await self.db.commit()

        # 4. Send email asynchronously across the internet
        await EmailService.send_otp_email(normalized_email, otp_str)

        return {
            "message": "If an eligible account exists with this email, a verification code will be sent.",
            "expires_in_seconds": 300,
        }

    async def verify_otp(self, email: str, otp: str) -> str:
        normalized_email = email.strip().lower()
        now = datetime.now(timezone.utc)

        stmt = (
            select(PasswordResetOtpModel)
            .where(
                PasswordResetOtpModel.email == normalized_email,
                PasswordResetOtpModel.used == False,
                PasswordResetOtpModel.expires_at > now,
            )
            .order_by(PasswordResetOtpModel.created_at.desc())
        )
        result = await self.db.execute(stmt)
        record = result.scalars().first()

        if not record or record.attempts >= 5:
            raise ValueError("Verification code is invalid or has expired. Please request a new code.")

        expected_hash = hash_otp(normalized_email, otp.strip())
        if record.otp_hash != expected_hash:
            record.attempts += 1
            await self.db.commit()
            remaining = max(0, 5 - record.attempts)
            if remaining == 0:
                raise ValueError("Too many failed attempts. This code is now invalid. Request a new code.")
            raise ValueError(f"Invalid verification code. {remaining} attempt(s) remaining.")

        # Code is valid: generate single-use reset token
        reset_token = secrets.token_urlsafe(32)
        record.verified = True
        record.reset_token_hash = hash_reset_token(reset_token)
        await self.db.commit()

        return reset_token

    async def reset_password(self, email: str, reset_token: str, new_password: str) -> bool:
        normalized_email = email.strip().lower()
        validate_password_strength(new_password)
        now = datetime.now(timezone.utc)

        token_hash = hash_reset_token(reset_token)
        stmt = (
            select(PasswordResetOtpModel)
            .where(
                PasswordResetOtpModel.email == normalized_email,
                PasswordResetOtpModel.reset_token_hash == token_hash,
                PasswordResetOtpModel.verified == True,
                PasswordResetOtpModel.used == False,
                PasswordResetOtpModel.expires_at > now,
            )
            .order_by(PasswordResetOtpModel.created_at.desc())
        )
        result = await self.db.execute(stmt)
        record = result.scalars().first()

        if not record:
            raise ValueError("Invalid or expired reset session. Please start the password reset again.")

        # Find user account (matching by username or email)
        user_stmt = select(UserModel).where(
            (UserModel.username == normalized_email) | (UserModel.username == email.strip())
        )
        user_res = await self.db.execute(user_stmt)
        user = user_res.scalars().first()

        if user:
            # Update password
            user.password_hash = get_password_hash(new_password)

            # Revoke all existing sessions for this user
            revoke_stmt = (
                update(UserSessionModel)
                .where(UserSessionModel.user_id == user.id)
                .values(revoked=True)
            )
            await self.db.execute(revoke_stmt)

        # Mark token as used to prevent replay
        record.used = True
        await self.db.commit()

        return True
