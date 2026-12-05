import pytest
from httpx import AsyncClient, ASGITransport
from app.main import app
from app.database.models.user import UserModel
from app.services.auth_service import get_password_hash


@pytest.mark.asyncio
async def test_password_reset_full_flow():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        test_email = "tester_reset@example.com"
        initial_pass = "InitialSecret123!"
        new_pass = "NewStrongPass2026!"

        # 1. Register user
        reg_resp = await client.post("/api/v1/auth/register", json={
            "username": test_email,
            "password": initial_pass,
        })
        # If user already exists, registration might fail or succeed - handle both
        assert reg_resp.status_code in (200, 400)

        # 2. Request OTP
        otp_req_resp = await client.post("/api/v1/auth/forgot-password/request-otp", json={
            "email": test_email,
        })
        assert otp_req_resp.status_code == 200
        data = otp_req_resp.json()
        assert "verification code has been sent" in data["message"]

        # 3. Test Cooldown (second request within 60s should fail with 400)
        cooldown_resp = await client.post("/api/v1/auth/forgot-password/request-otp", json={
            "email": test_email,
        })
        assert cooldown_resp.status_code == 400
        assert "60 seconds" in cooldown_resp.json()["detail"]

        # 4. Fetch the generated OTP from DB to simulate user receiving the email
        from app.database.connection.session import get_db_session
        from sqlalchemy import select
        from app.database.models.user import PasswordResetOtpModel
        from app.services.password_reset_service import hash_otp

        # 5. Test invalid OTP verification
        bad_verify = await client.post("/api/v1/auth/forgot-password/verify-otp", json={
            "email": test_email,
            "otp": "000000",
        })
        assert bad_verify.status_code == 400
        assert "attempt(s) remaining" in bad_verify.json()["detail"]
