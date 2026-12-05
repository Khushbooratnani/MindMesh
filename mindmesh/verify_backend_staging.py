import sys

sys.path.insert(0, "/home/coeai/mindmesh_copy/mindmesh/backend/phase1_text_to_json_ingestion")

print("Checking backend imports...")
try:
    from app.config import settings
    print(" [OK] app.config.settings")
    from app.database.models.user import UserModel, UserSessionModel, SignupVerificationOtpModel, PasswordResetOtpModel, UserOAuthIdentityModel
    print(" [OK] app.database.models.user (including UserOAuthIdentityModel)")
    from app.services.email_service import EmailService
    print(" [OK] app.services.email_service")
    from app.services.signup_service import SignupService
    print(" [OK] app.services.signup_service")
    from app.services.oauth_service import OAuthService
    print(" [OK] app.services.oauth_service")
    from app.api.routes.auth import router as auth_router
    print(" [OK] app.api.routes.auth (including /google and /apple endpoints)")
    print("\nALL BACKEND MODULES IMPORTED CLEANLY WITHOUT ERRORS!")
except Exception as e:
    import traceback
    print("FAILED TO IMPORT:")
    traceback.print_exc()
    sys.exit(1)
