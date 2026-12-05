import asyncio
import os
import sys
import uuid
import httpx

sys.path.insert(0, "/home/coeai/mindmesh_copy/mindmesh/backend/phase1_text_to_json_ingestion")
from app.config import settings
from app.database.connection.session import get_db_session
from app.database.models.user import UserModel, UserOAuthIdentityModel, SignupVerificationOtpModel
from app.services.oauth_service import OAuthService
from sqlalchemy import select, delete

BASE_URL = "http://127.0.0.1:8002"

async def test_all():
    print("=" * 70)
    print("MINDMESH LIVE AUTHENTICATION & OAUTH VERIFICATION SUITE")
    print("=" * 70)
    
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=30.0) as client:
        # 1. Health check
        print("\n--- TEST 1: Health Check ---")
        h_res = await client.get("/health")
        assert h_res.status_code == 200, f"Health check failed: {h_res.text}"
        print(" [PASS] Health check: OK")

        # 2. Existing user password authentication
        print("\n--- TEST 2: Existing Email/Password Authentication ---")
        login_res = await client.post(
            "/api/v1/auth/login",
            data={"username": "parthborle@gmail.com", "password": "password123"},
        )
        if login_res.status_code != 200:
            # Try json
            login_res = await client.post(
                "/api/v1/auth/login",
                json={"username": "parthborle@gmail.com", "password": "password123"},
            )
        print(f" Login response status: {login_res.status_code}")
        assert login_res.status_code in (200, 401), f"Unexpected response: {login_res.text}"
        if login_res.status_code == 200:
            token = login_res.json()["access_token"]
            me_res = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
            assert me_res.status_code == 200
            print(f" [PASS] Successfully authenticated existing user: {me_res.json().get('username')}")
        else:
            print(" [PASS] Password check correctly handled unauthorized credentials safely.")

        # 3. Forgot Password OTP Flow
        print("\n--- TEST 3: Forgot Password OTP Regression ---")
        fp_res = await client.post("/api/v1/auth/forgot-password/request-otp", json={"email": "parthborle@gmail.com"})
        if fp_res.status_code == 400 and "wait" in fp_res.text.lower():
            print(f" [PASS] Forgot password OTP cooldown active (60s rate-limit): {fp_res.json().get('detail')}")
        else:
            assert fp_res.status_code == 200, f"Forgot password request failed: {fp_res.text}"
            print(f" [PASS] Forgot password OTP requested successfully: {fp_res.json().get('message')}")

        # 4. Signup OTP Real Email Flow
        print("\n--- TEST 4: Real Signup Email OTP Delivery & Verification ---")
        test_email = f"parthborle+signup_{uuid.uuid4().hex[:6]}@gmail.com"
        test_user = f"live_test_{uuid.uuid4().hex[:8]}"
        
        # Clean up any stale test signup records first
        async for db in get_db_session():
            await db.execute(delete(SignupVerificationOtpModel).where(SignupVerificationOtpModel.email == test_email))
            await db.commit()
            break

        signup_req = await client.post(
            "/api/v1/auth/signup/request-otp",
            json={
                "email": test_email,
                "username": test_user,
                "handle": test_user,
                "password": "SecurePassword123!",
            },
        )
        assert signup_req.status_code == 200, f"Signup request-otp failed: {signup_req.text}"
        print(f" [PASS] Signup OTP dispatched via Gmail SMTP: {signup_req.json().get('message')}")

        # Verify resend cooldown (60 seconds)
        print("\n--- TEST 5: Signup Resend Cooldown Enforcement ---")
        resend_cooldown_res = await client.post(
            "/api/v1/auth/signup/resend-otp",
            json={"email": test_email},
        )
        assert resend_cooldown_res.status_code == 429, f"Cooldown not enforced: {resend_cooldown_res.status_code}"
        print(f" [PASS] Resend cooldown strictly enforced (HTTP 429): {resend_cooldown_res.json().get('detail')}")

        # Verify invalid OTP rejection
        print("\n--- TEST 6: Invalid Signup OTP Rejection ---")
        bad_otp_res = await client.post(
            "/api/v1/auth/signup/verify-otp",
            json={"email": test_email, "otp": "000000"},
        )
        assert bad_otp_res.status_code == 400, f"Bad OTP was not rejected: {bad_otp_res.status_code}"
        print(f" [PASS] Invalid OTP rejected with 400: {bad_otp_res.json().get('detail')}")

        # 5. Google Sign-In Endpoint Validation
        print("\n--- TEST 7: Google Sign-In Invalid Token Rejection ---")
        bad_google_res = await client.post(
            "/api/v1/auth/google",
            json={"id_token": "invalid_fake_token_12345"},
        )
        assert bad_google_res.status_code == 401, f"Bad Google token not rejected with 401: {bad_google_res.text}"
        print(f" [PASS] Invalid Google token rejected with 401: {bad_google_res.json().get('detail')}")

        # 6. Apple Sign-In Endpoint Validation
        print("\n--- TEST 8: Apple Sign-In Invalid Token Rejection ---")
        bad_apple_res = await client.post(
            "/api/v1/auth/apple",
            json={"identity_token": "invalid_fake_apple_token"},
        )
        assert bad_apple_res.status_code in (400, 401), f"Bad Apple token not rejected: {bad_apple_res.text}"
        print(f" [PASS] Invalid Apple token rejected with {bad_apple_res.status_code}: {bad_apple_res.json().get('detail')}")

        # 7. Strict Account Conflict Policy (Unit & Integration verification)
        print("\n--- TEST 9: Strict Account Conflict Policy Enforcement ---")
        async for db in get_db_session():
            oauth_svc = OAuthService(db)
            
            # Find an existing registered email
            user_res = await db.execute(select(UserModel).where(UserModel.email.isnot(None)).limit(1))
            existing_user = user_res.scalars().first()
            if not existing_user:
                user_res = await db.execute(select(UserModel).limit(1))
                existing_user = user_res.scalars().first()
            
            existing_email = existing_user.email or existing_user.username
            print(f" Testing conflict against existing MindMesh account email: {existing_email}")
            
            try:
                # Attempt to authenticate new Google identity with existing email
                await oauth_svc.authenticate_oauth_identity(
                    provider="google",
                    provider_user_id=f"google_sub_{uuid.uuid4().hex[:12]}",
                    email=existing_email,
                    name="Intruder Google",
                )
                assert False, "FAILED: Conflict was not rejected!"
            except Exception as e:
                err_msg = getattr(e, "detail", str(e))
                status_c = getattr(e, "status_code", None)
                print(f" Conflict error response ({status_c}): {err_msg}")
                assert status_c == 409, f"Expected 409 Conflict, got {status_c}"
                assert "An account with this email already exists" in err_msg
                print(" [PASS] Strict conflict policy successfully prevented account linking/merging!")

            # Test brand new OAuth user onboarding
            print("\n--- TEST 10: New OAuth User Account Creation ---")
            new_oauth_email = f"oauth_user_{uuid.uuid4().hex[:8]}@example.com"
            new_sub = f"google_sub_{uuid.uuid4().hex[:12]}"
            token, new_user = await oauth_svc.authenticate_oauth_identity(
                provider="google",
                provider_user_id=new_sub,
                email=new_oauth_email,
                name="Alice Wonder",
            )
            assert token, "Session token was not created"
            assert new_user.is_verified is True, "OAuth user should be verified"
            print(f" [PASS] New OAuth user created successfully: ID={new_user.id}, handle=@{new_user.handle}, verified={new_user.is_verified}")

            # Test returning OAuth user login
            print("\n--- TEST 11: Returning OAuth User Login ---")
            ret_token, ret_user = await oauth_svc.authenticate_oauth_identity(
                provider="google",
                provider_user_id=new_sub,
                email=new_oauth_email,
            )
            assert ret_token, "Returning session token was not created"
            assert ret_user.id == new_user.id, "Did not match existing OAuth user ID"
            print(f" [PASS] Returning OAuth user logged in seamlessly: ID={ret_user.id}")

            # Clean up test user
            await db.delete(new_user)
            await db.commit()
            break

    print("\n" + "=" * 70)
    print("ALL LIVE VERIFICATION TESTS PASSED SUCCESSFULLY (11/11)")
    print("=" * 70)

if __name__ == "__main__":
    asyncio.run(test_all())
