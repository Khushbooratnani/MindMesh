import sys
sys.path.insert(0, "/home/coeai/mindmesh_copy/mindmesh/backend/phase1_text_to_json_ingestion")
from app.config import settings
print("search_min_relevance_score:", getattr(settings, "search_min_relevance_score", "NOT SET"))
print("search_evidence_min_score:", getattr(settings, "search_evidence_min_score", "NOT SET"))
