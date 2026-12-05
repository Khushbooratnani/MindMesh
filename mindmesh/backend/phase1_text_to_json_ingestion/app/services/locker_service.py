import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update, delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database.models.locker import PrivateLockerModel, LockerSessionModel, LockerSecurityQuestionModel
from app.services.auth_service import get_password_hash, verify_password, get_token_hash

class LockerService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create_locker(
        self, user_id: str, password: str, questions: list[dict] | None = None
    ) -> tuple[PrivateLockerModel, str]:
        """Creates a private locker requiring at least 3 security questions and returns the locker model and plaintext recovery key."""
        stmt = select(PrivateLockerModel).where(PrivateLockerModel.user_id == user_id)
        result = await self.db.execute(stmt)
        if result.scalar_one_or_none():
            raise ValueError("Locker already exists for this user")

        if len(password) < 8:
            raise ValueError("Locker password must be at least 8 characters long.")

        # Security-question enrollment is mandatory for all new lockers (minimum 3 independent questions)
        if not questions or len(questions) < 3:
            raise ValueError("Mandatory security-question enrollment requires at least 3 configured questions.")

        for q in questions:
            if not q.get("question_id") or not q.get("question_text") or not q.get("answer", "").strip():
                raise ValueError("All 3 security questions must include valid question IDs, prompts, and answers.")

        recovery_key = secrets.token_hex(16)

        new_locker = PrivateLockerModel(
            user_id=user_id,
            password_hash=get_password_hash(password),
            recovery_key_hash=get_password_hash(recovery_key),
        )
        self.db.add(new_locker)
        await self.db.flush()

        # Enroll mandatory security questions
        for q in questions:
            q_id = q.get("question_id", "").strip()
            q_text = q.get("question_text", "").strip()
            ans = q.get("answer", "").strip()
            salt = secrets.token_hex(16)
            ans_hash = hashlib.pbkdf2_hmac("sha256", ans.lower().encode("utf-8"), salt.encode("utf-8"), 100_000).hex()

            sq = LockerSecurityQuestionModel(
                locker_id=new_locker.id,
                question_id=q_id,
                question_text=q_text,
                answer_hash=ans_hash,
                salt=salt,
            )
            self.db.add(sq)

        await self.db.commit()
        await self.db.refresh(new_locker)
        return new_locker, recovery_key

    async def unlock(self, user_id: str, password: str) -> str | None:
        """Verifies locker password with row-level locking and returns a raw session token if valid."""
        stmt = (
            select(PrivateLockerModel)
            .where(PrivateLockerModel.user_id == user_id)
            .with_for_update()
        )
        result = await self.db.execute(stmt)
        locker = result.scalar_one_or_none()
        
        if not locker:
            return None
            
        # Check lockout
        now = datetime.now(timezone.utc)
        lockout = locker.lockout_until
        if lockout:
            if lockout.tzinfo is None:
                lockout = lockout.replace(tzinfo=timezone.utc)
            if lockout > now:
                remaining = int((lockout - now).total_seconds())
                raise PermissionError(
                    f"Locker is temporarily locked due to too many failed attempts. Try again in {remaining}s."
                )
            else:
                # Lockout expired, reset counters
                locker.failed_attempts = 0
                locker.lockout_until = None

        if not verify_password(password, locker.password_hash):
            stmt_inc = (
                update(PrivateLockerModel)
                .where(PrivateLockerModel.id == locker.id)
                .values(failed_attempts=PrivateLockerModel.failed_attempts + 1)
                .returning(PrivateLockerModel.failed_attempts)
            )
            result = await self.db.execute(stmt_inc)
            new_attempts = result.scalar_one()
            if new_attempts >= 5:
                await self.db.execute(
                    update(PrivateLockerModel)
                    .where(PrivateLockerModel.id == locker.id)
                    .values(lockout_until=now + timedelta(minutes=5))
                )
            await self.db.commit()
            return None

        # Reset failed attempts on success
        await self.db.execute(
            update(PrivateLockerModel)
            .where(PrivateLockerModel.id == locker.id)
            .values(failed_attempts=0, lockout_until=None)
        )
        
        raw_token = secrets.token_urlsafe(32)
        token_hash = get_token_hash(raw_token)
        
        session = LockerSessionModel(
            token_hash=token_hash,
            locker_id=locker.id,
            expires_at=now + timedelta(days=1), # Long max lifetime, but activity checked
            last_activity_at=now,
            revoked=False
        )
        self.db.add(session)
        await self.db.commit()
        
        return raw_token

    async def get_active_locker_session(self, user_id: str, raw_token: str) -> LockerSessionModel | None:
        """Validates locker session token, checks inactivity, and resets timer."""
        token_hash = get_token_hash(raw_token)
        
        stmt = select(LockerSessionModel).join(PrivateLockerModel).where(
            LockerSessionModel.token_hash == token_hash,
            LockerSessionModel.revoked == False,
            PrivateLockerModel.user_id == user_id
        )
        result = await self.db.execute(stmt)
        session = result.scalar_one_or_none()
        
        if not session:
            return None
            
        now = datetime.now(timezone.utc)
        last_activity = session.last_activity_at
        if last_activity.tzinfo is None:
            last_activity = last_activity.replace(tzinfo=timezone.utc)
        
        # Check 120s inactivity
        timeout_seconds = settings.private_locker_idle_timeout_seconds
        if (now - last_activity).total_seconds() > timeout_seconds:
            session.revoked = True
            await self.db.commit()
            return None
            
        # Reset activity timer
        session.last_activity_at = now
        await self.db.commit()
        await self.db.refresh(session)
        return session

    # Alias for API contract consistency
    validate_locker_session = get_active_locker_session

    async def lock(self, user_id: str, raw_token: str) -> None:
        """Manually revokes a locker session."""
        token_hash = get_token_hash(raw_token)
        
        stmt = select(LockerSessionModel).join(PrivateLockerModel).where(
            LockerSessionModel.token_hash == token_hash,
            PrivateLockerModel.user_id == user_id
        )
        result = await self.db.execute(stmt)
        session = result.scalar_one_or_none()
        
        if session:
            session.revoked = True
            await self.db.commit()

    async def get_locker_status(self, user_id: str) -> dict:
        """Returns locker setup status without returning secret state."""
        stmt = select(PrivateLockerModel).where(PrivateLockerModel.user_id == user_id)
        result = await self.db.execute(stmt)
        locker = result.scalar_one_or_none()
        
        now = datetime.now(timezone.utc)
        is_locked_out = False
        if locker is not None and locker.lockout_until is not None:
            lockout = locker.lockout_until
            if lockout.tzinfo is None:
                lockout = lockout.replace(tzinfo=timezone.utc)
            is_locked_out = lockout > now

        return {
            "has_locker": locker is not None,
            "locked_out": is_locked_out
        }

    async def change_password(self, user_id: str, old_password: str, new_password: str) -> bool:
        stmt = (
            select(PrivateLockerModel)
            .where(PrivateLockerModel.user_id == user_id)
            .with_for_update()
        )
        result = await self.db.execute(stmt)
        locker = result.scalar_one_or_none()
        
        if not locker:
            return False

        # Lockout check
        now = datetime.now(timezone.utc)
        lockout = locker.lockout_until
        if lockout:
            if lockout.tzinfo is None:
                lockout = lockout.replace(tzinfo=timezone.utc)
            if lockout > now:
                remaining = int((lockout - now).total_seconds())
                raise PermissionError(
                    f"Locker is temporarily locked due to too many failed attempts. Try again in {remaining}s."
                )
            else:
                locker.failed_attempts = 0
                locker.lockout_until = None

        if not verify_password(old_password, locker.password_hash):
            stmt_inc = (
                update(PrivateLockerModel)
                .where(PrivateLockerModel.id == locker.id)
                .values(failed_attempts=PrivateLockerModel.failed_attempts + 1)
                .returning(PrivateLockerModel.failed_attempts)
            )
            result = await self.db.execute(stmt_inc)
            new_attempts = result.scalar_one()
            if new_attempts >= 5:
                await self.db.execute(
                    update(PrivateLockerModel)
                    .where(PrivateLockerModel.id == locker.id)
                    .values(lockout_until=now + timedelta(minutes=5))
                )
            await self.db.commit()
            return False
            
        locker.password_hash = get_password_hash(new_password)
        locker.failed_attempts = 0
        locker.lockout_until = None

        # Revoke all active locker sessions after password change
        await self.db.execute(
            update(LockerSessionModel)
            .where(LockerSessionModel.locker_id == locker.id, LockerSessionModel.revoked == False)
            .values(revoked=True)
        )
        await self.db.commit()
        return True

    async def recover_password(self, user_id: str, recovery_key: str, new_password: str) -> tuple[bool, str | None]:
        stmt = (
            select(PrivateLockerModel)
            .where(PrivateLockerModel.user_id == user_id)
            .with_for_update()
        )
        result = await self.db.execute(stmt)
        locker = result.scalar_one_or_none()
        
        if not locker:
            return False, None

        now = datetime.now(timezone.utc)
        lockout = locker.lockout_until
        if lockout:
            if lockout.tzinfo is None:
                lockout = lockout.replace(tzinfo=timezone.utc)
            if lockout <= now:
                locker.failed_attempts = 0
                locker.lockout_until = None

        if not verify_password(recovery_key, locker.recovery_key_hash):
            if lockout and lockout > now:
                remaining = int((lockout - now).total_seconds())
                raise PermissionError(
                    f"Locker is temporarily locked due to too many failed attempts. Try again in {remaining}s."
                )
            stmt_inc = (
                update(PrivateLockerModel)
                .where(PrivateLockerModel.id == locker.id)
                .values(failed_attempts=PrivateLockerModel.failed_attempts + 1)
                .returning(PrivateLockerModel.failed_attempts)
            )
            result = await self.db.execute(stmt_inc)
            new_attempts = result.scalar_one()
            if new_attempts >= 5:
                await self.db.execute(
                    update(PrivateLockerModel)
                    .where(PrivateLockerModel.id == locker.id)
                    .values(lockout_until=now + timedelta(minutes=5))
                )
            await self.db.commit()
            return False, None
            
        # Rotate recovery key: generate fresh recovery key and invalidate old key
        new_recovery_key = secrets.token_hex(16)
        await self.db.execute(
            update(PrivateLockerModel)
            .where(PrivateLockerModel.id == locker.id)
            .values(
                recovery_key_hash=get_password_hash(new_recovery_key),
                password_hash=get_password_hash(new_password),
                failed_attempts=0,
                lockout_until=None
            )
        )

        # Revoke all active locker sessions
        await self.db.execute(
            update(LockerSessionModel)
            .where(LockerSessionModel.locker_id == locker.id, LockerSessionModel.revoked == False)
            .values(revoked=True)
        )
        await self.db.commit()
        return True, new_recovery_key

    async def revoke_all_user_locker_sessions(self, user_id: str) -> None:
        """Revokes all active locker sessions for a user (e.g. on user logout)."""
        stmt = select(PrivateLockerModel).where(PrivateLockerModel.user_id == user_id)
        result = await self.db.execute(stmt)
        locker = result.scalar_one_or_none()
        if locker:
            await self.db.execute(
                update(LockerSessionModel)
                .where(LockerSessionModel.locker_id == locker.id, LockerSessionModel.revoked == False)
                .values(revoked=True)
            )
            await self.db.commit()

    async def setup_security_questions(
        self, user_id: str, questions: list[dict], current_password: str | None = None
    ) -> bool:
        """
        Configures between 3 and 5 security questions for a private locker.
        Answers are normalized and stored as salted PBKDF2-SHA256 hashes.
        Plaintext answers are never stored or logged.
        """
        if not questions or len(questions) < 3 or len(questions) > 5:
            raise ValueError("You must configure at least 3 (and at most 5) security questions.")

        stmt = select(PrivateLockerModel).where(PrivateLockerModel.user_id == user_id)
        result = await self.db.execute(stmt)
        locker = result.scalar_one_or_none()
        if not locker:
            raise ValueError("Locker does not exist. Please initialize your locker first.")

        if current_password:
            if not verify_password(current_password, locker.password_hash):
                raise ValueError("Incorrect current locker password.")

        # Remove any existing questions for this locker
        await self.db.execute(
            delete(LockerSecurityQuestionModel).where(LockerSecurityQuestionModel.locker_id == locker.id)
        )

        for q in questions:
            q_id = q.get("question_id", "").strip()
            q_text = q.get("question_text", "").strip()
            ans = q.get("answer", "").strip()

            if not q_id or not q_text or not ans:
                raise ValueError("Each security question must include an ID, text, and answer.")

            salt = secrets.token_hex(16)
            ans_hash = hashlib.pbkdf2_hmac("sha256", ans.lower().encode("utf-8"), salt.encode("utf-8"), 100_000).hex()

            sq = LockerSecurityQuestionModel(
                locker_id=locker.id,
                question_id=q_id,
                question_text=q_text,
                answer_hash=ans_hash,
                salt=salt,
            )
            self.db.add(sq)

        await self.db.commit()
        return True

    async def get_security_questions(self, user_id: str) -> list[dict]:
        """
        Retrieves configured security questions for the user's locker.
        Security guarantee: Returns ONLY question_id and question_text. Never answers or hashes.
        """
        stmt = (
            select(LockerSecurityQuestionModel)
            .join(PrivateLockerModel, LockerSecurityQuestionModel.locker_id == PrivateLockerModel.id)
            .where(PrivateLockerModel.user_id == user_id)
            .order_by(LockerSecurityQuestionModel.created_at.asc())
        )
        result = await self.db.execute(stmt)
        records = result.scalars().all()
        return [{"question_id": r.question_id, "question_text": r.question_text} for r in records]

    async def recover_with_security_questions(self, user_id: str, answers: list[dict], new_password: str) -> bool:
        """
        Recovers locker password using configured security questions.
        Enforces:
        - Lockout protection (max 5 failed attempts -> 5 min lockout).
        - Matching all configured answers (or minimum 3 if 3+ configured).
        - Atomic password updating and active session revocation.
        """
        if len(new_password) < 8:
            raise ValueError("New password must be at least 8 characters long.")

        stmt = select(PrivateLockerModel).where(PrivateLockerModel.user_id == user_id).with_for_update()
        result = await self.db.execute(stmt)
        locker = result.scalar_one_or_none()
        if not locker:
            raise ValueError("Locker does not exist.")

        # Check lockout
        now = datetime.now(timezone.utc)
        lockout = locker.lockout_until
        if lockout:
            if lockout.tzinfo is None:
                lockout = lockout.replace(tzinfo=timezone.utc)
            if lockout > now:
                remaining = int((lockout - now).total_seconds())
                raise PermissionError(f"Locker is temporarily locked due to failed attempts. Try again in {remaining}s.")
            else:
                locker.failed_attempts = 0
                locker.lockout_until = None

        # Fetch configured questions
        q_stmt = select(LockerSecurityQuestionModel).where(LockerSecurityQuestionModel.locker_id == locker.id)
        q_res = await self.db.execute(q_stmt)
        configured_questions = {q.question_id: q for q in q_res.scalars().all()}

        if not configured_questions:
            raise ValueError("No security questions have been configured for this locker.")

        # Answer map
        provided_answers = {a.get("question_id", "").strip(): a.get("answer", "").strip().lower() for a in answers}

        # Validate answers
        all_correct = True
        matched_count = 0

        for q_id, q_record in configured_questions.items():
            user_ans = provided_answers.get(q_id, "")
            if not user_ans:
                all_correct = False
                break
            computed_hash = hashlib.pbkdf2_hmac(
                "sha256", user_ans.encode("utf-8"), q_record.salt.encode("utf-8"), 100_000
            ).hex()
            if not secrets.compare_digest(computed_hash, q_record.answer_hash):
                all_correct = False
                break
            matched_count += 1

        if not all_correct or matched_count < len(configured_questions):
            locker.failed_attempts += 1
            if locker.failed_attempts >= 5:
                locker.lockout_until = now + timedelta(minutes=5)
            await self.db.commit()
            raise ValueError("Incorrect security question answers. Please check your answers and try again.")

        # All answers verified! Update password atomically
        locker.password_hash = get_password_hash(new_password)
        locker.failed_attempts = 0
        locker.lockout_until = None

        # Revoke all active locker sessions
        await self.db.execute(
            update(LockerSessionModel)
            .where(LockerSessionModel.locker_id == locker.id, LockerSessionModel.revoked == False)
            .values(revoked=True)
        )
        await self.db.commit()
        return True
