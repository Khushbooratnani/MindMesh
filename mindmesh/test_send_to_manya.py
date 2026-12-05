import asyncio
import sys
sys.path.insert(0, "/home/coeai/mindmesh_copy/mindmesh/backend/phase1_text_to_json_ingestion")
from app.config import settings
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
import smtplib

async def test_send():
    target = "manyakate4@gmail.com"
    otp_code = "789123"
    
    msg = EmailMessage()
    msg["Subject"] = "MindMesh — Verify Your Email"
    msg["From"] = formataddr(("MindMesh", settings.smtp_from_email))
    msg["Reply-To"] = settings.smtp_from_email
    msg["To"] = target
    msg["Date"] = formatdate(localtime=True)
    domain = settings.smtp_from_email.split("@")[-1] if "@" in settings.smtp_from_email else "gmail.com"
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
    from app.services.email_service import EmailService
    html_content = EmailService._build_signup_html(otp_code)

    msg.set_content(text_content)
    msg.add_alternative(html_content, subtype="html")

    server = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15)
    server.ehlo()
    if settings.smtp_tls:
        server.starttls()
        server.ehlo()
    clean_pw = settings.smtp_password.strip().replace(" ", "")
    server.login(settings.smtp_user.strip(), clean_pw)
    send_res = server.send_message(msg)
    server.quit()
    print("Send result:", send_res)
    print("SUCCESS: Delivered to", target)

if __name__ == "__main__":
    asyncio.run(test_send())
