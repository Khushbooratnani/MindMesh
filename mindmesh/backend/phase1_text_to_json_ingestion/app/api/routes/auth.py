from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status, Request
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.connection.session import get_db_session
from app.database.models.user import UserModel
from app.api.dependencies.auth import get_current_user, security
from app.services.auth_service import AuthService
from app.services.locker_service import LockerService
from app.services.password_reset_service import PasswordResetService
from app.services.signup_service import SignupService
from app.services.oauth_service import OAuthService

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class UserResponse(BaseModel):
    id: str
    username: str
    handle: Optional[str] = None
    email: Optional[str] = None
    full_name: Optional[str] = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class RegisterRequest(BaseModel):
    username: str
    password: str
    email: Optional[str] = None
    handle: Optional[str] = None
    full_name: Optional[str] = None


class UpdateUsernameRequest(BaseModel):
    username: str


class LoginJsonRequest(BaseModel):
    username: str
    password: str


@router.post("/register", response_model=UserResponse)
async def register(
    request: RegisterRequest,
    db: AsyncSession = Depends(get_db_session),
):
    auth_service = AuthService(db)
    try:
        user = await auth_service.register_user(
            username=request.username,
            password=request.password,
            email=request.email,
            handle=request.handle,
        )
        email_val = user.email or (user.username if "@" in user.username else None)
        name_val = request.full_name or (email_val.split("@")[0] if email_val else user.handle or user.username)
        return UserResponse(
            id=user.id,
            username=user.handle or user.username,
            handle=user.handle,
            email=email_val,
            full_name=name_val,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/username-available")
async def check_username_available(
    username: str,
    db: AsyncSession = Depends(get_db_session),
):
    """Check availability of a username handle in real-time."""
    auth_service = AuthService(db)
    is_avail = await auth_service.is_username_available(username)
    return {"username": username, "available": is_avail}


@router.get("/username-status")
async def get_username_status(
    current_user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
):
    """Fetch current username handle and 30-day cooldown status for caller."""
    auth_service = AuthService(db)
    return await auth_service.get_username_status(current_user.id)


@router.post("/update-username")
async def update_username(
    request: UpdateUsernameRequest,
    current_user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
):
    """Update username handle enforcing 30-day server-side cooldown."""
    auth_service = AuthService(db)
    try:
        return await auth_service.update_username(current_user.id, request.username)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


class SignupOtpRequest(BaseModel):
    email: str
    username: str
    password: str
    handle: Optional[str] = None
    full_name: Optional[str] = None


class VerifySignupOtpRequest(BaseModel):
    email: str
    otp: str
    invite_token: Optional[str] = None


class ResendSignupOtpRequest(BaseModel):
    email: str


@router.post("/signup/request-otp")
async def request_signup_otp(
    payload: SignupOtpRequest,
    db: AsyncSession = Depends(get_db_session),
):
    service = SignupService(db)
    try:
        return await service.request_signup_otp(
            email=payload.email,
            username=payload.username,
            password=payload.password,
            handle=payload.handle,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/signup/verify-otp")
async def verify_signup_otp(
    payload: VerifySignupOtpRequest,
    db: AsyncSession = Depends(get_db_session),
):
    service = SignupService(db)
    try:
        raw_token, user = await service.verify_signup_otp(
            email=payload.email,
            otp=payload.otp,
            invite_token=payload.invite_token,
        )
        email_val = user.email or (user.username if "@" in user.username else None)
        return {
            "message": "Account created and email verified successfully.",
            "access_token": raw_token,
            "token_type": "bearer",
            "user": {
                "id": user.id,
                "username": user.handle or user.username,
                "handle": user.handle,
                "email": email_val,
            },
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/signup/resend-otp")
async def resend_signup_otp(
    payload: ResendSignupOtpRequest,
    db: AsyncSession = Depends(get_db_session),
):
    service = SignupService(db)
    try:
        return await service.resend_signup_otp(payload.email)
    except ValueError as e:
        msg = str(e)
        if "wait" in msg.lower() or "cooldown" in msg.lower():
            raise HTTPException(status_code=429, detail=msg)
        raise HTTPException(status_code=400, detail=msg)


@router.post("/login", response_model=TokenResponse)
async def login(
    request: Request,
    db: AsyncSession = Depends(get_db_session),
):
    username: Optional[str] = None
    password: Optional[str] = None

    # Check content-type to handle both form-data / x-www-form-urlencoded AND json
    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        body = await request.json()
        username = body.get("username")
        password = body.get("password")
    else:
        form = await request.form()
        username = form.get("username")
        password = form.get("password")

    if not username or not password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Username and password are required",
        )

    auth_service = AuthService(db)
    user = await auth_service.authenticate_user(username, password)

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
        )

    if not getattr(user, "is_verified", True):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Email verification required. Please verify your email with the 6-digit OTP code before logging in.",
        )

    raw_token, session = await auth_service.create_session(user.id)
    return TokenResponse(access_token=raw_token)


class GoogleLoginRequest(BaseModel):
    id_token: str


class AppleLoginRequest(BaseModel):
    identity_token: str
    full_name: Optional[str] = None
    email: Optional[str] = None


@router.post("/google", response_model=TokenResponse)
async def google_login(
    payload: GoogleLoginRequest,
    db: AsyncSession = Depends(get_db_session),
):
    """
    Authenticate via Google OAuth 2.0 / OIDC.
    Validates token cryptographically, enforces strict account conflict policy,
    and returns session token.
    """
    oauth_svc = OAuthService(db)
    claims = await oauth_svc.verify_google_id_token(payload.id_token)
    raw_token, user = await oauth_svc.authenticate_oauth_identity(
        provider="google",
        provider_user_id=claims["provider_user_id"],
        email=claims.get("email"),
        name=claims.get("name"),
    )
    return TokenResponse(access_token=raw_token)


@router.post("/apple", response_model=TokenResponse)
async def apple_login(
    payload: AppleLoginRequest,
    db: AsyncSession = Depends(get_db_session),
):
    """
    Authenticate via Sign in with Apple.
    Validates Apple identity token, enforces strict account conflict policy,
    and returns session token.
    """
    oauth_svc = OAuthService(db)
    claims = await oauth_svc.verify_apple_identity_token(
        identity_token=payload.identity_token,
        full_name=payload.full_name,
        email_hint=payload.email,
    )
    raw_token, user = await oauth_svc.authenticate_oauth_identity(
        provider="apple",
        provider_user_id=claims["provider_user_id"],
        email=claims.get("email"),
        name=claims.get("name"),
    )
    return TokenResponse(access_token=raw_token)


class LinkedProviderItem(BaseModel):
    provider: str
    email: Optional[str] = None
    created_at: Optional[str] = None


class LinkedProvidersResponse(BaseModel):
    providers: list[LinkedProviderItem]
    has_password: bool


@router.get("/oauth/providers", response_model=LinkedProvidersResponse)
async def get_linked_oauth_providers(
    current_user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
):
    """List all third-party OAuth providers linked to the authenticated user account."""
    oauth_svc = OAuthService(db)
    providers = await oauth_svc.get_linked_providers(current_user.id)
    has_password = (
        bool(current_user.password_hash)
        and not current_user.password_hash.startswith("!oauth_disabled_")
    )
    return LinkedProvidersResponse(
        providers=[LinkedProviderItem(**p) for p in providers],
        has_password=has_password,
    )


@router.post("/oauth/link/google")
async def link_google_account(
    payload: GoogleLoginRequest,
    current_user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
):
    """Securely link a verified Google identity to the authenticated user account."""
    oauth_svc = OAuthService(db)
    claims = await oauth_svc.verify_google_id_token(payload.id_token)
    identity = await oauth_svc.link_oauth_identity(
        current_user=current_user,
        provider="google",
        provider_user_id=claims["provider_user_id"],
        email=claims.get("email"),
    )
    return {"message": "Google account linked successfully.", "provider": "google", "email": identity.email}


@router.post("/oauth/link/apple")
async def link_apple_account(
    payload: AppleLoginRequest,
    current_user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
):
    """Securely link a verified Apple identity to the authenticated user account."""
    oauth_svc = OAuthService(db)
    claims = await oauth_svc.verify_apple_identity_token(
        identity_token=payload.identity_token,
        full_name=payload.full_name,
        email_hint=payload.email,
    )
    identity = await oauth_svc.link_oauth_identity(
        current_user=current_user,
        provider="apple",
        provider_user_id=claims["provider_user_id"],
        email=claims.get("email"),
    )
    return {"message": "Apple account linked successfully.", "provider": "apple", "email": identity.email}


@router.post("/oauth/unlink/{provider}")
async def unlink_oauth_provider(
    provider: str,
    current_user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
):
    """Unlink a third-party OAuth provider from the authenticated user account."""
    if provider not in ("google", "apple"):
        raise HTTPException(status_code=400, detail="Invalid provider specified.")
    oauth_svc = OAuthService(db)
    await oauth_svc.unlink_oauth_identity(current_user=current_user, provider=provider)
    return {"message": f"{provider.capitalize()} account unlinked successfully."}


@router.post("/logout")
async def logout(
    request: Request,
    current_user: UserModel = Depends(get_current_user),
    credentials=Depends(security),
    db: AsyncSession = Depends(get_db_session),
):
    auth_service = AuthService(db)
    raw_token = credentials.credentials if credentials else None
    if raw_token:
        await auth_service.revoke_session(raw_token)

    # Revoke all active locker sessions on logout
    locker_service = LockerService(db)
    await locker_service.revoke_all_user_locker_sessions(current_user.id)

    return {"message": "Logged out successfully"}


@router.get("/me", response_model=UserResponse)
async def get_me(current_user: UserModel = Depends(get_current_user)):
    email_val = current_user.username if "@" in current_user.username else None
    name_val = email_val.split("@")[0] if email_val else current_user.username
    return UserResponse(
        id=current_user.id,
        username=current_user.username,
        email=email_val,
        full_name=name_val,
    )


class ForgotPasswordRequest(BaseModel):
    email: str


class VerifyOtpRequest(BaseModel):
    email: str
    otp: str


class ResetPasswordRequest(BaseModel):
    email: str
    reset_token: str
    new_password: str


@router.post("/forgot-password")
@router.post("/forgot-password/request-otp")
async def request_password_reset_otp(
    payload: ForgotPasswordRequest,
    db: AsyncSession = Depends(get_db_session),
):
    if not payload.email or not payload.email.strip():
        raise HTTPException(status_code=400, detail="Email address is required")
    service = PasswordResetService(db)
    try:
        result = await service.request_otp(payload.email)
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/forgot-password/verify-otp")
async def verify_password_reset_otp(
    payload: VerifyOtpRequest,
    db: AsyncSession = Depends(get_db_session),
):
    if not payload.email or not payload.otp:
        raise HTTPException(status_code=400, detail="Email and OTP code are required")
    service = PasswordResetService(db)
    try:
        reset_token = await service.verify_otp(payload.email, payload.otp)
        return {"reset_token": reset_token}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/forgot-password/reset-password")
async def complete_password_reset(
    payload: ResetPasswordRequest,
    db: AsyncSession = Depends(get_db_session),
):
    if not payload.email or not payload.reset_token or not payload.new_password:
        raise HTTPException(status_code=400, detail="Email, reset token, and new password are required")
    service = PasswordResetService(db)
    try:
        await service.reset_password(payload.email, payload.reset_token, payload.new_password)
        return {"message": "Password has been successfully reset. Please log in with your new password."}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

