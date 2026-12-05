import asyncio
import sys
import traceback

sys.path.insert(0, "/home/coeai/mindmesh_copy/mindmesh/backend/phase1_text_to_json_ingestion")
from app.config import settings
from app.services.email_service import EmailService

async def main():
    target = settings.smtp_from_email or "parthborle@gmail.com"
    print(f"Testing sending to: {target}")
    print(f"SMTP Host: {settings.smtp_host}:{settings.smtp_port}, TLS={settings.smtp_tls}, User={settings.smtp_user}")
    
    print("\n--- 1. Testing send_signup_otp_email ---")
    try:
        res1 = await EmailService.send_signup_otp_email(target, "654321")
        print(f"send_signup_otp_email result: {res1}")
    except Exception as e:
        print("send_signup_otp_email EXCEPTION:")
        traceback.print_exc()

    print("\n--- 2. Testing send_otp_email (Password Reset) ---")
    try:
        res2 = await EmailService.send_otp_email(target, "123456")
        print(f"send_otp_email result: {res2}")
    except Exception as e:
        print("send_otp_email EXCEPTION:")
        traceback.print_exc()

if __name__ == "__main__":
    asyncio.run(main())
