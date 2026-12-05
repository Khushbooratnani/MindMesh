import sys
sys.path.insert(0, "/home/coeai/mindmesh_copy/mindmesh/backend/phase1_text_to_json_ingestion")
from app.config import settings

print("GOOGLE_CLIENT_ID configured:", bool(getattr(settings, "google_client_id", "")))
print("APPLE_CLIENT_ID configured:", bool(getattr(settings, "apple_client_id", "")))
