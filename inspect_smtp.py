import sys
sys.path.insert(0, "/home/coeai/mindmesh_copy/mindmesh/backend/phase1_text_to_json_ingestion")
from app.config import settings

print("smtp_host:", settings.smtp_host)
print("smtp_port:", settings.smtp_port)
print("smtp_from_email:", settings.smtp_from_email)
print("smtp_tls:", settings.smtp_tls)
print("has_password:", bool(settings.smtp_password))
print("has_user:", bool(settings.smtp_user))
print("resend_api_key:", bool(getattr(settings, "resend_api_key", "")))
print("brevo_api_key:", bool(getattr(settings, "brevo_api_key", "")))
