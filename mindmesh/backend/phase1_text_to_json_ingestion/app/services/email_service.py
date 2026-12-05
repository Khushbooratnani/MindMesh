import asyncio
import json
import logging
import smtplib
import urllib.request
import urllib.error
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr

from app.config import settings

logger = logging.getLogger(__name__)


def _mask_email(email: str) -> str:
    """Masks an email for safe audit logging without leaking full PII."""
    if "@" not in email:
        return "***"
    local, domain = email.split("@", 1)
    if len(local) <= 2:
        masked_local = local[0] + "*"
    else:
        masked_local = local[0] + "*" * (len(local) - 2) + local[-1]
    return f"{masked_local}@{domain}"


class EmailService:
    @staticmethod
    async def send_otp_email(to_email: str, otp_code: str) -> bool:
        """
        Sends a 6-digit password reset verification OTP to the target email.
        Supports:
        1. Resend REST API (via resend_api_key)
        2. Brevo REST API (via brevo_api_key)
        3. Standard SMTP (Gmail, Brevo, SendGrid, custom SMTP via smtp_host/smtp_user/smtp_password)

        Guarantees:
        - NEVER logs plaintext OTP or credentials to logs or console.
        - Returns True ONLY if transmission succeeded via authorized provider.
        """
        masked = _mask_email(to_email)

        # 1. Try Resend REST API
        if getattr(settings, "resend_api_key", ""):
            return await EmailService._send_via_resend(to_email, otp_code, masked)

        # 2. Try Brevo REST API
        if getattr(settings, "brevo_api_key", ""):
            return await EmailService._send_via_brevo(to_email, otp_code, masked)

        # 3. Try Standard SMTP (e.g. Gmail SMTP, Brevo SMTP, etc.)
        if settings.smtp_host:
            return await EmailService._send_via_smtp(to_email, otp_code, masked)

        # 4. No provider configured
        logger.warning(
            f"[EMAIL_SERVICE] Cannot send OTP to {masked}: No SMTP or Email API credentials configured in .env."
        )
        return False

    @staticmethod
    async def send_signup_otp_email(to_email: str, otp_code: str) -> bool:
        """
        Sends a 6-digit email verification OTP for account signup.
        Guarantees:
        - NEVER logs plaintext OTP or credentials to logs or console.
        - Sender display name: MindMesh
        - Subject: MindMesh — Verify Your Email
        - Returns True ONLY if transmission succeeded via authorized provider.
        """
        masked = _mask_email(to_email)

        # 1. Try Resend REST API
        if getattr(settings, "resend_api_key", ""):
            return await EmailService._send_signup_via_resend(to_email, otp_code, masked)

        # 2. Try Brevo REST API
        if getattr(settings, "brevo_api_key", ""):
            return await EmailService._send_signup_via_brevo(to_email, otp_code, masked)

        # 3. Try Standard SMTP (e.g. Gmail SMTP)
        if settings.smtp_host:
            return await EmailService._send_signup_via_smtp(to_email, otp_code, masked)

        logger.warning(
            f"[EMAIL_SERVICE] Cannot send Signup OTP to {masked}: No SMTP or Email API credentials configured in .env."
        )
        return False

    @staticmethod
    async def _send_via_resend(to_email: str, otp_code: str, masked: str) -> bool:
        def _request():
            payload = {
                "from": settings.smtp_from_email or "MindMesh Security <onboarding@resend.dev>",
                "to": [to_email],
                "subject": "MindMesh — Password Reset Verification Code",
                "text": (
                    f"Your MindMesh password reset code is: {otp_code}\n\n"
                    f"This code will expire in 5 minutes.\n"
                    f"If you did not request a password reset, you can safely ignore this email.\n"
                ),
                "html": EmailService._build_html(otp_code),
            }
            req = urllib.request.Request(
                "https://api.resend.com/emails",
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {settings.resend_api_key}",
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                return resp.status in (200, 201)

        try:
            success = await asyncio.to_thread(_request)
            if success:
                logger.info(f"[EMAIL_SERVICE] Password reset OTP delivered successfully via Resend API to {masked}")
            return success
        except Exception as e:
            logger.error(f"[EMAIL_SERVICE] Resend API delivery error for {masked}: {e}")
            return False

    @staticmethod
    async def _send_via_brevo(to_email: str, otp_code: str, masked: str) -> bool:
        def _request():
            payload = {
                "sender": {"email": settings.smtp_from_email or "security@mindmesh.local", "name": "MindMesh Security"},
                "to": [{"email": to_email}],
                "subject": "MindMesh — Password Reset Verification Code",
                "htmlContent": EmailService._build_html(otp_code),
                "textContent": (
                    f"Your MindMesh password reset code is: {otp_code}\n\n"
                    f"This code will expire in 5 minutes.\n"
                    f"If you did not request a password reset, you can safely ignore this email.\n"
                ),
            }
            req = urllib.request.Request(
                "https://api.brevo.com/v3/smtp/email",
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "api-key": settings.brevo_api_key,
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                return resp.status in (200, 201)

        try:
            success = await asyncio.to_thread(_request)
            if success:
                logger.info(f"[EMAIL_SERVICE] Password reset OTP delivered successfully via Brevo API to {masked}")
            return success
        except Exception as e:
            logger.error(f"[EMAIL_SERVICE] Brevo API delivery error for {masked}: {e}")
            return False

    @staticmethod
    async def _send_via_smtp(to_email: str, otp_code: str, masked: str) -> bool:
        def _sync_send():
            from email.message import EmailMessage
            from email.utils import formataddr, formatdate, make_msgid

            domain = settings.smtp_from_email.split("@")[-1] if "@" in settings.smtp_from_email else "gmail.com"
            msg = EmailMessage()
            msg["Subject"] = "MindMesh — Password Reset Verification Code"
            msg["From"] = formataddr(("MindMesh", settings.smtp_from_email))
            msg["Reply-To"] = settings.smtp_from_email
            msg["To"] = to_email.strip()
            msg["Date"] = formatdate(localtime=True)
            msg["Message-ID"] = make_msgid(domain=domain)

            text_content = (
                "MindMesh\n"
                "Password Reset Request\n\n"
                "Use the following verification code to reset your MindMesh account password.\n\n"
                f"{otp_code}\n\n"
                "This code expires in 5 minutes.\n"
                "If you did not request this reset, you can ignore this email.\n\n"
                "MindMesh Security\n"
            )
            html_content = EmailService._build_html(otp_code)

            msg.set_content(text_content)
            msg.add_alternative(html_content, subtype="html")

            if settings.smtp_port == 465:
                server = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=15)
                server.ehlo()
            else:
                server = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15)
                server.ehlo()
                if settings.smtp_tls:
                    server.starttls()
                    server.ehlo()

            if settings.smtp_user and settings.smtp_password:
                clean_pw = settings.smtp_password.strip().replace(" ", "")
                server.login(settings.smtp_user.strip(), clean_pw)

            server.send_message(msg)
            server.quit()

        try:
            await asyncio.to_thread(_sync_send)
            logger.info(f"[EMAIL_SERVICE] Password reset OTP delivered successfully via SMTP to {masked}")
            return True
        except Exception as e:
            logger.error(f"[EMAIL_SERVICE] SMTP delivery error for {masked}: {e}")
            return False

    @staticmethod
    def _build_html(otp_code: str) -> str:
        return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>MindMesh Verification Code</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif; background-color: #FAF7F0; margin: 0; padding: 24px; color: #233529; }}
    .container {{ max-width: 480px; margin: 0 auto; background: #FFFFFF; border-radius: 16px; border: 1px solid #E5DFD5; padding: 32px; box-shadow: 0 4px 12px rgba(0, 0, 0, 0.04); }}
    .brand {{ color: #2D4A36; font-size: 24px; font-weight: 800; letter-spacing: -0.5px; margin-bottom: 20px; }}
    .title {{ font-size: 18px; font-weight: 700; color: #233529; margin: 0 0 10px 0; }}
    .subtitle {{ font-size: 14px; color: #5E7A64; line-height: 1.5; margin: 0 0 20px 0; }}
    .code-box {{ background: #EAF2EC; border: 1px solid #C8E2CF; border-radius: 12px; padding: 20px; text-align: center; font-size: 34px; font-weight: 800; letter-spacing: 8px; color: #2D4A36; font-family: SFMono-Regular, Menlo, Monaco, Consolas, 'Liberation Mono', monospace; margin: 24px 0; }}
    .notice {{ font-size: 13px; color: #5E7A64; line-height: 1.5; margin: 16px 0 0 0; }}
    .footer {{ font-size: 12px; color: #8B9E90; margin-top: 28px; border-top: 1px solid #F0ECE4; padding-top: 16px; font-weight: 600; }}
  </style>
</head>
<body>
  <div class="container">
    <div class="brand">🌿 MindMesh</div>
    <div class="title">Password Reset Request</div>
    <div class="subtitle">Use the following verification code to reset your MindMesh account password.</div>
    <div class="code-box">{otp_code}</div>
    <div class="notice">This code expires in <strong>5 minutes</strong>.<br>If you did not request this reset, you can ignore this email.</div>
    <div class="footer">MindMesh Security</div>
  </div>
</body>
</html>"""

    @staticmethod
    async def _send_signup_via_resend(to_email: str, otp_code: str, masked: str) -> bool:
        def _request():
            payload = {
                "from": settings.smtp_from_email or "MindMesh Security <onboarding@resend.dev>",
                "to": [to_email],
                "subject": "MindMesh — Verify Your Email",
                "text": (
                    f"Welcome to MindMesh!\n\n"
                    f"Your email verification code is: {otp_code}\n\n"
                    f"This code will expire in 5 minutes.\n"
                    f"If you did not create a MindMesh account, you can safely ignore this email.\n"
                ),
                "html": EmailService._build_signup_html(otp_code),
            }
            req = urllib.request.Request(
                "https://api.resend.com/emails",
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {settings.resend_api_key}",
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                return resp.status in (200, 201)

        try:
            success = await asyncio.to_thread(_request)
            if success:
                logger.info(f"[EMAIL_SERVICE] Signup verification OTP delivered successfully via Resend API to {masked}")
            return success
        except Exception as e:
            logger.error(f"[EMAIL_SERVICE] Resend API signup delivery error for {masked}: {e}")
            return False

    @staticmethod
    async def _send_signup_via_brevo(to_email: str, otp_code: str, masked: str) -> bool:
        def _request():
            payload = {
                "sender": {"email": settings.smtp_from_email or "security@mindmesh.local", "name": "MindMesh"},
                "to": [{"email": to_email}],
                "subject": "MindMesh — Verify Your Email",
                "htmlContent": EmailService._build_signup_html(otp_code),
                "textContent": (
                    f"Welcome to MindMesh!\n\n"
                    f"Your email verification code is: {otp_code}\n\n"
                    f"This code will expire in 5 minutes.\n"
                    f"If you did not create a MindMesh account, you can safely ignore this email.\n"
                ),
            }
            req = urllib.request.Request(
                "https://api.brevo.com/v3/smtp/email",
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "api-key": settings.brevo_api_key,
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                return resp.status in (200, 201)

        try:
            success = await asyncio.to_thread(_request)
            if success:
                logger.info(f"[EMAIL_SERVICE] Signup verification OTP delivered successfully via Brevo API to {masked}")
            return success
        except Exception as e:
            logger.error(f"[EMAIL_SERVICE] Brevo API signup delivery error for {masked}: {e}")
            return False

    @staticmethod
    async def _send_signup_via_smtp(to_email: str, otp_code: str, masked: str) -> bool:
        def _sync_send():
            from email.message import EmailMessage
            from email.utils import formataddr, formatdate, make_msgid

            domain = settings.smtp_from_email.split("@")[-1] if "@" in settings.smtp_from_email else "gmail.com"
            msg = EmailMessage()
            msg["Subject"] = "MindMesh — Verify Your Email"
            msg["From"] = formataddr(("MindMesh", settings.smtp_from_email))
            msg["Reply-To"] = settings.smtp_from_email
            msg["To"] = to_email.strip()
            msg["Date"] = formatdate(localtime=True)
            msg["Message-ID"] = make_msgid(domain=domain)

            text_content = (
                "MindMesh\n"
                "Welcome to MindMesh!\n\n"
                "Use the following verification code to verify your email address and activate your account:\n\n"
                f"{otp_code}\n\n"
                "This code expires in 5 minutes.\n"
                "If you did not sign up for MindMesh, you can safely ignore this email.\n\n"
                "MindMesh Security\n"
            )
            html_content = EmailService._build_signup_html(otp_code)

            msg.set_content(text_content)
            msg.add_alternative(html_content, subtype="html")

            if settings.smtp_port == 465:
                server = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=15)
                server.ehlo()
            else:
                server = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15)
                server.ehlo()
                if settings.smtp_tls:
                    server.starttls()
                    server.ehlo()

            if settings.smtp_user and settings.smtp_password:
                clean_pw = settings.smtp_password.strip().replace(" ", "")
                server.login(settings.smtp_user.strip(), clean_pw)

            server.send_message(msg)
            server.quit()

        try:
            await asyncio.to_thread(_sync_send)
            logger.info(f"[EMAIL_SERVICE] Signup verification OTP delivered successfully via SMTP to {masked}")
            return True
        except Exception as e:
            logger.error(f"[EMAIL_SERVICE] SMTP signup delivery error for {masked}: {e}")
            return False

    @staticmethod
    def _build_signup_html(otp_code: str) -> str:
        return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>MindMesh — Verify Your Email</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif; background-color: #FAF7F0; margin: 0; padding: 24px; color: #233529; }}
    .container {{ max-width: 480px; margin: 0 auto; background: #FFFFFF; border-radius: 16px; border: 1px solid #E5DFD5; padding: 32px; box-shadow: 0 4px 12px rgba(0, 0, 0, 0.04); }}
    .brand {{ color: #2D4A36; font-size: 24px; font-weight: 800; letter-spacing: -0.5px; margin-bottom: 20px; }}
    .title {{ font-size: 18px; font-weight: 700; color: #233529; margin: 0 0 10px 0; }}
    .subtitle {{ font-size: 14px; color: #5E7A64; line-height: 1.5; margin: 0 0 20px 0; }}
    .code-box {{ background: #EAF2EC; border: 1px solid #C8E2CF; border-radius: 12px; padding: 20px; text-align: center; font-size: 34px; font-weight: 800; letter-spacing: 8px; color: #2D4A36; font-family: SFMono-Regular, Menlo, Monaco, Consolas, 'Liberation Mono', monospace; margin: 24px 0; }}
    .notice {{ font-size: 13px; color: #5E7A64; line-height: 1.5; margin: 16px 0 0 0; }}
    .footer {{ font-size: 12px; color: #8B9E90; margin-top: 28px; border-top: 1px solid #F0ECE4; padding-top: 16px; font-weight: 600; }}
  </style>
</head>
<body>
  <div class="container">
    <div class="brand">🌿 MindMesh</div>
    <div class="title">Verify Your Email Address</div>
    <div class="subtitle">Welcome to MindMesh. Enter the verification code below to activate your sovereign cognitive vault:</div>
    <div class="code-box">{otp_code}</div>
    <div class="notice">This code expires in <strong>5 minutes</strong>.<br>If you did not create a MindMesh account, you can safely ignore this email.</div>
    <div class="footer">MindMesh Security</div>
  </div>
</body>
</html>"""

