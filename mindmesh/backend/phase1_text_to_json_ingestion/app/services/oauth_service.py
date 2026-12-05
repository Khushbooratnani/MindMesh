import base64
import json
import logging
import re
import secrets
import time
import uuid
from typing import Optional

import httpx
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database.models.user import UserModel, UserOAuthIdentityModel
from app.services.auth_service import AuthService, validate_username_handle

logger = logging.getLogger(__name__)

# Cache Apple public keys for 1 hour to avoid excessive network requests
_APPLE_KEYS_CACHE: dict = {"keys": [], "expires_at": 0}


def _int_from_base64url(s: str) -> int:
    """Decode base64url-encoded string to integer."""
    rem = len(s) % 4
    if rem > 0:
        s += "=" * (4 - rem)
    data = base64.urlsafe_b64decode(s)
    return int.from_bytes(data, byteorder="big")


class OAuthService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def verify_google_id_token(self, id_token: str) -> dict:
        """
        Cryptographically validates a Google ID Token using Google's public tokeninfo service.
        Ensures:
        - Valid token format and signature verified by Google.
        - Issuer is accounts.google.com or https://accounts.google.com.
        - Audience matches configured google_client_id if set.
        - Expiration is valid.
        - Returns stable subject ID ('sub') and verified email.
        """
        if not id_token or not id_token.strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Google ID token is required.",
            )

        token = id_token.strip()
        url = f"https://oauth2.googleapis.com/tokeninfo?id_token={token}"

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(url)
        except Exception as e:
            logger.error(f"[OAUTH] Google tokeninfo network error: {e}")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Unable to reach Google authentication service. Please try again.",
            )

        if resp.status_code != 200:
            logger.warning(f"[OAUTH] Google tokeninfo rejected token with status {resp.status_code}")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired Google authentication token.",
            )

        data = resp.json()

        # 1. Verify issuer
        iss = data.get("iss", "")
        if iss not in ("https://accounts.google.com", "accounts.google.com"):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid Google token issuer.",
            )

        # 2. Verify audience if configured (supports Web, iOS, Android, and comma-separated IDs)
        allowed_google_audiences = set()
        for cid in [settings.google_client_id, settings.google_ios_client_id, settings.google_android_client_id]:
            if cid and cid.strip():
                for piece in cid.split(","):
                    if piece.strip():
                        allowed_google_audiences.add(piece.strip())

        if allowed_google_audiences:
            aud = data.get("aud", "")
            if aud not in allowed_google_audiences:
                logger.warning(f"[OAUTH] Google token audience mismatch: {aud} not in {allowed_google_audiences}")
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Google authentication audience mismatch.",
                )

        # 3. Verify stable subject identifier
        sub = data.get("sub")
        if not sub:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing stable subject ID in Google token.",
            )

        # 4. Email verification check
        email = data.get("email")
        email_verified = data.get("email_verified")
        is_verified = str(email_verified).lower() in ("true", "1")

        if email and not is_verified:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Google email address has not been verified by Google.",
            )

        return {
            "provider": "google",
            "provider_user_id": str(sub),
            "email": email.strip().lower() if email else None,
            "name": data.get("name") or data.get("given_name"),
        }

    async def verify_apple_identity_token(
        self,
        identity_token: str,
        full_name: Optional[str] = None,
        email_hint: Optional[str] = None,
    ) -> dict:
        """
        Cryptographically validates an Apple Identity Token (JWT) using Apple's public JWKS.
        Ensures:
        - Signature valid against Apple's RSA public keys.
        - Issuer is https://appleid.apple.com.
        - Token is unexpired.
        - Returns stable subject ID ('sub') and email (supports Apple Hide My Email).
        """
        if not identity_token or not identity_token.strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Apple identity token is required.",
            )

        parts = identity_token.strip().split(".")
        if len(parts) != 3:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Malformed Apple identity token format.",
            )

        header_b64, payload_b64, signature_b64 = parts

        def _b64decode(s: str) -> bytes:
            rem = len(s) % 4
            if rem > 0:
                s += "=" * (4 - rem)
            return base64.urlsafe_b64decode(s)

        try:
            header = json.loads(_b64decode(header_b64).decode("utf-8"))
            payload = json.loads(_b64decode(payload_b64).decode("utf-8"))
            signature = _b64decode(signature_b64)
        except Exception:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Unable to decode Apple identity token.",
            )

        kid = header.get("kid")
        alg = header.get("alg")
        if alg != "RS256" or not kid:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Unsupported Apple token algorithm or missing key ID.",
            )

        # Fetch Apple JWKS (cached)
        now = time.time()
        apple_keys = _APPLE_KEYS_CACHE.get("keys", [])
        if not apple_keys or now > _APPLE_KEYS_CACHE.get("expires_at", 0):
            try:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    resp = await client.get("https://appleid.apple.com/auth/keys")
                    if resp.status_code == 200:
                        apple_keys = resp.json().get("keys", [])
                        _APPLE_KEYS_CACHE["keys"] = apple_keys
                        _APPLE_KEYS_CACHE["expires_at"] = now + 3600
            except Exception as e:
                logger.error(f"[OAUTH] Failed to fetch Apple JWKS: {e}")
                if not apple_keys:
                    raise HTTPException(
                        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                        detail="Unable to reach Apple verification service. Please try again.",
                    )

        matching_key = next((k for k in apple_keys if k.get("kid") == kid), None)
        if not matching_key:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Unknown Apple public key ID.",
            )

        # Cryptographic RSA signature verification
        try:
            n_int = _int_from_base64url(matching_key["n"])
            e_int = _int_from_base64url(matching_key["e"])
            public_numbers = rsa.RSAPublicNumbers(e=e_int, n=n_int)
            public_key = public_numbers.public_key()

            signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
            public_key.verify(
                signature,
                signing_input,
                padding.PKCS1v15(),
                hashes.SHA256(),
            )
        except Exception as e:
            logger.warning(f"[OAUTH] Apple token cryptographic signature verification failed: {e}")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid Apple token signature.",
            )

        # Verify claims
        if payload.get("iss") != "https://appleid.apple.com":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid Apple token issuer.",
            )

        exp = payload.get("exp", 0)
        if now > exp:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Apple identity token has expired.",
            )

        allowed_apple_audiences = set()
        for cid in [settings.apple_client_id, settings.apple_bundle_id]:
            if cid and cid.strip():
                for piece in cid.split(","):
                    if piece.strip():
                        allowed_apple_audiences.add(piece.strip())

        if allowed_apple_audiences:
            aud = payload.get("aud")
            if aud not in allowed_apple_audiences:
                logger.warning(f"[OAUTH] Apple token audience mismatch: {aud} not in {allowed_apple_audiences}")
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Apple authentication audience mismatch.",
                )

        sub = payload.get("sub")
        if not sub:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing stable subject ID in Apple token.",
            )

        # Apple may only send email on first login
        token_email = payload.get("email")
        final_email = (token_email or email_hint or "").strip().lower() or None

        return {
            "provider": "apple",
            "provider_user_id": str(sub),
            "email": final_email,
            "name": full_name,
        }

    async def authenticate_oauth_identity(
        self,
        provider: str,
        provider_user_id: str,
        email: Optional[str],
        name: Optional[str] = None,
    ) -> tuple[str, UserModel]:
        """
        Unified OAuth 2.0 authentication handler enforcing the Strict No-Merge Policy:
        
        1. Existing Provider Identity -> Login returning user.
        2. New Provider Identity:
           - If email conflicts with existing MindMesh password/other account:
             Reject with 409 Conflict:
             "An account with this email already exists. Please sign in using your existing login method."
           - If no conflict:
             Create new MindMesh account with verified status and unique handle.
        """
        auth_svc = AuthService(self.db)

        # 1. Check if this exact provider identity is already registered
        identity_stmt = select(UserOAuthIdentityModel).where(
            UserOAuthIdentityModel.provider == provider,
            UserOAuthIdentityModel.provider_user_id == provider_user_id,
        )
        identity_res = await self.db.execute(identity_stmt)
        existing_identity = identity_res.scalar_one_or_none()

        if existing_identity:
            user_stmt = select(UserModel).where(UserModel.id == existing_identity.user_id)
            user_res = await self.db.execute(user_stmt)
            user = user_res.scalar_one_or_none()
            if user:
                raw_token, _ = await auth_svc.create_session(user.id)
                return raw_token, user

        # 2. Strict Conflict Policy: Check for existing account with the same email
        if email:
            normalized_email = email.strip().lower()
            conflict_stmt = select(UserModel).where(
                or_(
                    func.lower(UserModel.email) == normalized_email,
                    func.lower(UserModel.username) == normalized_email,
                )
            )
            conflict_res = await self.db.execute(conflict_stmt)
            conflicting_user = conflict_res.scalar_one_or_none()

            if conflicting_user:
                logger.info(
                    f"[OAUTH_CONFLICT] Rejecting registration for {provider} identity: "
                    f"Email already belongs to user {conflicting_user.id}"
                )
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="An account with this email already exists. Please sign in using your existing login method.",
                )

        # 3. Brand new user account creation
        # Derive initial handle
        clean_handle = await self._generate_unique_handle(name, email, provider)

        new_user = UserModel(
            id=str(uuid.uuid4()),
            username=clean_handle,
            handle=clean_handle,
            email=email.strip().lower() if email else None,
            # Inaccessible random password marker to preserve NOT NULL constraint securely
            password_hash="!oauth_disabled_" + secrets.token_hex(16),
            is_verified=True,  # Trusted OAuth provider verified email
            username_changed_at=None,
        )
        self.db.add(new_user)
        await self.db.flush()

        # Link OAuth provider identity
        new_identity = UserOAuthIdentityModel(
            id=str(uuid.uuid4()),
            user_id=new_user.id,
            provider=provider,
            provider_user_id=provider_user_id,
            email=email.strip().lower() if email else None,
        )
        self.db.add(new_identity)
        await self.db.commit()
        await self.db.refresh(new_user)

        logger.info(
            f"[OAUTH_SUCCESS] Created new user {new_user.id} (@{clean_handle}) via {provider}"
        )

        raw_token, _ = await auth_svc.create_session(new_user.id)
        return raw_token, new_user

    async def _generate_unique_handle(
        self,
        name: Optional[str],
        email: Optional[str],
        provider: str,
    ) -> str:
        """Generates an available, RFC-compliant 3–30 char username handle."""
        auth_svc = AuthService(self.db)

        base = ""
        if name:
            base = re.sub(r"[^a-zA-Z0-9_]", "", name.strip().replace(" ", "_").lower())
        if not base and email:
            prefix = email.split("@")[0]
            base = re.sub(r"[^a-zA-Z0-9_]", "", prefix.lower())
        if not base:
            base = f"{provider}_user"

        base = base[:20]
        if len(base) < 3:
            base = f"{base}mesh"

        # Check if base handle is available
        if await auth_svc.is_username_available(base):
            return base

        # Append random numbers until unique
        for _ in range(20):
            suffix = str(secrets.randbelow(9000) + 1000)
            candidate = f"{base[:25]}_{suffix}"
            if await auth_svc.is_username_available(candidate):
                return candidate

        return f"{provider}_{uuid.uuid4().hex[:10]}"

    async def link_oauth_identity(
        self,
        current_user: UserModel,
        provider: str,
        provider_user_id: str,
        email: Optional[str] = None,
    ) -> UserOAuthIdentityModel:
        """
        Securely links a verified third-party OAuth provider identity to an authenticated MindMesh user.
        Rejects linking if this provider identity is already attached to a different MindMesh account.
        """
        # 1. Check if this exact provider identity is already claimed
        identity_stmt = select(UserOAuthIdentityModel).where(
            UserOAuthIdentityModel.provider == provider,
            UserOAuthIdentityModel.provider_user_id == provider_user_id,
        )
        identity_res = await self.db.execute(identity_stmt)
        existing_identity = identity_res.scalar_one_or_none()

        if existing_identity:
            if existing_identity.user_id == current_user.id:
                return existing_identity
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"This {provider.capitalize()} account is already linked to another MindMesh user.",
            )

        # 2. Check if the current user already has this provider linked
        user_provider_stmt = select(UserOAuthIdentityModel).where(
            UserOAuthIdentityModel.user_id == current_user.id,
            UserOAuthIdentityModel.provider == provider,
        )
        user_prov_res = await self.db.execute(user_provider_stmt)
        user_prov = user_prov_res.scalar_one_or_none()
        if user_prov:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"You already have a {provider.capitalize()} account linked. Please unlink it before linking a new one.",
            )

        # 3. Create link
        new_identity = UserOAuthIdentityModel(
            id=str(uuid.uuid4()),
            user_id=current_user.id,
            provider=provider,
            provider_user_id=provider_user_id,
            email=email.strip().lower() if email else None,
        )
        self.db.add(new_identity)
        await self.db.commit()
        await self.db.refresh(new_identity)
        logger.info(f"[OAUTH_LINK] User {current_user.id} linked {provider} identity ({provider_user_id})")
        return new_identity

    async def unlink_oauth_identity(
        self,
        current_user: UserModel,
        provider: str,
    ) -> bool:
        """
        Safely unlinks an OAuth provider from an authenticated user.
        Prevents unlinking if the user has no password and no other linked OAuth provider.
        """
        # Find identity
        identity_stmt = select(UserOAuthIdentityModel).where(
            UserOAuthIdentityModel.user_id == current_user.id,
            UserOAuthIdentityModel.provider == provider,
        )
        identity_res = await self.db.execute(identity_stmt)
        identity = identity_res.scalar_one_or_none()
        if not identity:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No linked {provider.capitalize()} account found.",
            )

        # Check all identities for this user
        all_identities_stmt = select(UserOAuthIdentityModel).where(
            UserOAuthIdentityModel.user_id == current_user.id
        )
        all_res = await self.db.execute(all_identities_stmt)
        all_identities = all_res.scalars().all()

        has_password = (
            current_user.password_hash
            and not current_user.password_hash.startswith("!oauth_disabled_")
        )
        other_oauth_count = len([i for i in all_identities if i.provider != provider])

        if not has_password and other_oauth_count == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot unlink your only sign-in method. Please set a password or link another provider first.",
            )

        await self.db.delete(identity)
        await self.db.commit()
        logger.info(f"[OAUTH_UNLINK] User {current_user.id} unlinked {provider}")
        return True

    async def get_linked_providers(self, user_id: str) -> list[dict]:
        """Returns the list of linked OAuth providers for a user."""
        stmt = select(UserOAuthIdentityModel).where(UserOAuthIdentityModel.user_id == user_id)
        res = await self.db.execute(stmt)
        identities = res.scalars().all()
        return [
            {
                "provider": idn.provider,
                "email": idn.email,
                "created_at": idn.created_at.isoformat() if idn.created_at else None,
            }
            for idn in identities
        ]
