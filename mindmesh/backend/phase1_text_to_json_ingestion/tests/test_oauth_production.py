import base64
import json
import time
import uuid
import pytest
from httpx import AsyncClient, ASGITransport
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from fastapi import HTTPException

from app.main import app
from app.config import settings
from app.database.connection.session import get_db_session
from app.database.models.user import UserModel, UserOAuthIdentityModel
from app.services.oauth_service import OAuthService
from app.services.auth_service import AuthService


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("utf-8").rstrip("=")


def _generate_rsa_key_and_jwk():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()
    pub_numbers = public_key.public_numbers()

    def int_to_b64(val: int) -> str:
        b = val.to_bytes((val.bit_length() + 7) // 8, byteorder="big")
        return _b64url_encode(b)

    jwk = {
        "kty": "RSA",
        "kid": "test-apple-key-1",
        "use": "sig",
        "alg": "RS256",
        "n": int_to_b64(pub_numbers.n),
        "e": int_to_b64(pub_numbers.e),
    }
    return private_key, jwk


def _create_mock_apple_jwt(private_key, kid: str, claims: dict) -> str:
    header = {"alg": "RS256", "kid": kid}
    header_b64 = _b64url_encode(json.dumps(header).encode("utf-8"))
    payload_b64 = _b64url_encode(json.dumps(claims).encode("utf-8"))
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")

    signature = private_key.sign(
        signing_input,
        padding.PKCS1v15(),
        hashes.SHA256(),
    )
    sig_b64 = _b64url_encode(signature)
    return f"{header_b64}.{payload_b64}.{sig_b64}"


@pytest.mark.asyncio
async def test_google_token_verification_success(monkeypatch, db_session):
    async with db_session() as db:
        oauth_svc = OAuthService(db)

        # Mock Google tokeninfo endpoint
        async def mock_get(self, url, **kwargs):
            class MockResponse:
                status_code = 200

                def json(self):
                    return {
                        "iss": "https://accounts.google.com",
                        "aud": "mindmesh-web-client.apps.googleusercontent.com",
                        "sub": "google-sub-12345",
                        "email": "google_user@example.com",
                        "email_verified": "true",
                        "name": "Google Test User",
                    }

            return MockResponse()

        monkeypatch.setattr("httpx.AsyncClient.get", mock_get)
        monkeypatch.setattr(settings, "google_client_id", "mindmesh-web-client.apps.googleusercontent.com")

        claims = await oauth_svc.verify_google_id_token("mock-google-id-token")
        assert claims["provider"] == "google"
        assert claims["provider_user_id"] == "google-sub-12345"
        assert claims["email"] == "google_user@example.com"
        assert claims["name"] == "Google Test User"


@pytest.mark.asyncio
async def test_google_token_rejection_wrong_audience(monkeypatch, db_session):
    async with db_session() as db:
        oauth_svc = OAuthService(db)

        async def mock_get(self, url, **kwargs):
            class MockResponse:
                status_code = 200

                def json(self):
                    return {
                        "iss": "https://accounts.google.com",
                        "aud": "wrong-client-id.apps.googleusercontent.com",
                        "sub": "google-sub-12345",
                        "email": "user@example.com",
                        "email_verified": "true",
                    }

            return MockResponse()

        monkeypatch.setattr("httpx.AsyncClient.get", mock_get)
        monkeypatch.setattr(settings, "google_client_id", "expected-client-id.apps.googleusercontent.com")
        monkeypatch.setattr(settings, "google_ios_client_id", "")
        monkeypatch.setattr(settings, "google_android_client_id", "")

        with pytest.raises(HTTPException) as exc:
            await oauth_svc.verify_google_id_token("mock-token")
        assert exc.value.status_code == 401
        assert "audience mismatch" in exc.value.detail


@pytest.mark.asyncio
async def test_google_token_rejection_unverified_email(monkeypatch, db_session):
    async with db_session() as db:
        oauth_svc = OAuthService(db)

        async def mock_get(self, url, **kwargs):
            class MockResponse:
                status_code = 200

                def json(self):
                    return {
                        "iss": "https://accounts.google.com",
                        "aud": "valid-client",
                        "sub": "google-sub-12345",
                        "email": "unverified@example.com",
                        "email_verified": "false",
                    }

            return MockResponse()

        monkeypatch.setattr("httpx.AsyncClient.get", mock_get)
        monkeypatch.setattr(settings, "google_client_id", "valid-client")

        with pytest.raises(HTTPException) as exc:
            await oauth_svc.verify_google_id_token("mock-token")
        assert exc.value.status_code == 400
        assert "not been verified" in exc.value.detail


@pytest.mark.asyncio
async def test_apple_token_verification_success(monkeypatch, db_session):
    async with db_session() as db:
        oauth_svc = OAuthService(db)
        private_key, jwk = _generate_rsa_key_and_jwk()

        # Mock Apple JWKS cache
        from app.services import oauth_service
        oauth_service._APPLE_KEYS_CACHE = {
            "keys": [jwk],
            "expires_at": time.time() + 3600,
        }

        monkeypatch.setattr(settings, "apple_client_id", "com.mindmesh.service")

        now = int(time.time())
        claims_in_jwt = {
            "iss": "https://appleid.apple.com",
            "aud": "com.mindmesh.service",
            "exp": now + 600,
            "sub": "apple-sub-998877",
            "email": "privaterelay@privaterelay.appleid.com",
        }
        token = _create_mock_apple_jwt(private_key, jwk["kid"], claims_in_jwt)

        result = await oauth_svc.verify_apple_identity_token(token, full_name="Apple User")
        assert result["provider"] == "apple"
        assert result["provider_user_id"] == "apple-sub-998877"
        assert result["email"] == "privaterelay@privaterelay.appleid.com"
        assert result["name"] == "Apple User"


@pytest.mark.asyncio
async def test_apple_token_expired_rejection(monkeypatch, db_session):
    async with db_session() as db:
        oauth_svc = OAuthService(db)
        private_key, jwk = _generate_rsa_key_and_jwk()

        from app.services import oauth_service
        oauth_service._APPLE_KEYS_CACHE = {
            "keys": [jwk],
            "expires_at": time.time() + 3600,
        }

        claims_in_jwt = {
            "iss": "https://appleid.apple.com",
            "aud": "com.mindmesh.service",
            "exp": int(time.time()) - 100,  # Expired
            "sub": "apple-sub-expired",
        }
        token = _create_mock_apple_jwt(private_key, jwk["kid"], claims_in_jwt)

        with pytest.raises(HTTPException) as exc:
            await oauth_svc.verify_apple_identity_token(token)
        assert exc.value.status_code == 401
        assert "expired" in exc.value.detail


@pytest.mark.asyncio
async def test_oauth_signup_and_existing_login(db_session):
    async with db_session() as db:
        oauth_svc = OAuthService(db)

        # 1. New user signs up via Google
        provider_user_id = f"g-sub-{uuid.uuid4().hex[:8]}"
        email = f"oauth_user_{uuid.uuid4().hex[:6]}@example.com"
        raw_token, user = await oauth_svc.authenticate_oauth_identity(
            provider="google",
            provider_user_id=provider_user_id,
            email=email,
            name="OAuth Newbie",
        )
        assert raw_token is not None
        assert user.is_verified is True
        assert user.password_hash.startswith("!oauth_disabled_")
        assert user.email == email

        # 2. Existing user logs in again with same provider identity
        raw_token_2, user_2 = await oauth_svc.authenticate_oauth_identity(
            provider="google",
            provider_user_id=provider_user_id,
            email=email,
            name="OAuth Newbie",
        )
        assert raw_token_2 is not None
        assert user_2.id == user.id


@pytest.mark.asyncio
async def test_strict_conflict_policy_prevents_silent_merge(db_session):
    async with db_session() as db:
        auth_svc = AuthService(db)
        oauth_svc = OAuthService(db)

        # 1. Existing user registered with password
        conflict_email = f"conflict_{uuid.uuid4().hex[:6]}@example.com"
        existing_user = await auth_svc.register_user(
            username=conflict_email,
            password="StrongPassword123!",
            email=conflict_email,
        )
        assert existing_user is not None

        # 2. Third party tries to sign up with the same email via Apple
        with pytest.raises(HTTPException) as exc:
            await oauth_svc.authenticate_oauth_identity(
                provider="apple",
                provider_user_id=f"apple-sub-{uuid.uuid4().hex[:8]}",
                email=conflict_email,
                name="Conflict Impersonator",
            )
        assert exc.value.status_code == 409
        assert "already exists" in exc.value.detail


@pytest.mark.asyncio
async def test_authenticated_account_linking_and_unlinking(db_session):
    async with db_session() as db:
        auth_svc = AuthService(db)
        oauth_svc = OAuthService(db)

        # 1. User registers with email & password
        email = f"linking_user_{uuid.uuid4().hex[:6]}@example.com"
        user = await auth_svc.register_user(
            username=email,
            password="StrongPassword123!",
            email=email,
        )

        # 2. User links Google account
        google_sub = f"g-link-{uuid.uuid4().hex[:8]}"
        link = await oauth_svc.link_oauth_identity(
            current_user=user,
            provider="google",
            provider_user_id=google_sub,
            email=email,
        )
        assert link.provider == "google"
        assert link.user_id == user.id

        # 3. Check linked providers list
        providers = await oauth_svc.get_linked_providers(user.id)
        assert len(providers) == 1
        assert providers[0]["provider"] == "google"

        # 4. Another user tries to link the same Google account -> should fail
        other_user = await auth_svc.register_user(
            username=f"other_{uuid.uuid4().hex[:6]}@example.com",
            password="OtherPass123!",
        )
        with pytest.raises(HTTPException) as exc:
            await oauth_svc.link_oauth_identity(
                current_user=other_user,
                provider="google",
                provider_user_id=google_sub,
                email=email,
            )
        assert exc.value.status_code == 409

        # 5. User unlinks Google account (allowed because user has password)
        unlinked = await oauth_svc.unlink_oauth_identity(user, "google")
        assert unlinked is True

        providers_after = await oauth_svc.get_linked_providers(user.id)
        assert len(providers_after) == 0


@pytest.mark.asyncio
async def test_safe_unlinking_prevents_lockout_for_oauth_only_user(db_session):
    async with db_session() as db:
        oauth_svc = OAuthService(db)

        # User signed up via Apple (no password)
        apple_sub = f"apple-only-{uuid.uuid4().hex[:8]}"
        _, user = await oauth_svc.authenticate_oauth_identity(
            provider="apple",
            provider_user_id=apple_sub,
            email=f"apple_only_{uuid.uuid4().hex[:6]}@example.com",
        )

        # Attempting to unlink Apple must fail because user has no password
        with pytest.raises(HTTPException) as exc:
            await oauth_svc.unlink_oauth_identity(user, "apple")
        assert exc.value.status_code == 400
        assert "Cannot unlink your only sign-in method" in exc.value.detail


@pytest.mark.asyncio
async def test_oauth_api_endpoints_full_cycle(monkeypatch):
    # Mock Google verify on API
    async def mock_verify(self, id_token: str):
        return {
            "provider": "google",
            "provider_user_id": "google-e2e-sub-12345",
            "email": "e2e_google_user@example.com",
            "name": "E2E Google User",
        }

    monkeypatch.setattr(OAuthService, "verify_google_id_token", mock_verify)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        # 1. Login via Google endpoint
        login_resp = await client.post("/api/v1/auth/google", json={"id_token": "valid-token"})
        assert login_resp.status_code == 200
        token_data = login_resp.json()
        assert "access_token" in token_data
        token = token_data["access_token"]

        # 2. Access /me endpoint
        me_resp = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert me_resp.status_code == 200

        # 3. Check linked providers endpoint
        prov_resp = await client.get("/api/v1/auth/oauth/providers", headers={"Authorization": f"Bearer {token}"})
        assert prov_resp.status_code == 200
        prov_data = prov_resp.json()
        assert any(p["provider"] == "google" for p in prov_data["providers"])
        assert prov_data["has_password"] is False

        # 4. Logout endpoint revokes session
        logout_resp = await client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {token}"})
        assert logout_resp.status_code == 200

        # 5. Token is now revoked
        revoked_resp = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert revoked_resp.status_code == 401
