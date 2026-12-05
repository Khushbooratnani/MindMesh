import asyncio
import sys
from typing import Optional

sys.path.insert(0, "/home/coeai/mindmesh_copy/mindmesh/backend/phase1_text_to_json_ingestion")
from app.database.connection.session import get_db_session
from app.services.memory_search_service import MemorySearchService
from app.services.evidence_checker import (
    _memory_text_corpus,
    passes_city_filter,
    passes_entity_filter,
    extract_explicit_city,
)
from app.services.dialog_state_tracker import KNOWN_CITIES, ENTITY_TYPES
from app.config import settings

TEST_QUERIES = [
    "cafe",
    "cafes in Dehradun",
    "Goa",
    "coffee cafes in Goa with good coffee and brew",
    "pizza",
    "Hungry",
    "Moon",
    "suggest some places to visit",
]

async def diagnose():
    print(f"DIAGNOSTIC TEST — Evidence Gate Analysis")
    print(f"Settings: search_min_relevance_score={settings.search_min_relevance_score}, search_evidence_min_score={settings.search_evidence_min_score}\n")
    
    async for db in get_db_session():
        search_svc = MemorySearchService()
        
        for q in TEST_QUERIES:
            print("=" * 80)
            print(f"QUERY: '{q}'")
            
            # 1. Check extracted city and entity
            city = extract_explicit_city(q, KNOWN_CITIES)
            entity = None
            q_lower = q.lower()
            for ent in ENTITY_TYPES:
                if ent in q_lower:
                    entity = ent
                    break
            print(f" Extracted city: {city}")
            print(f" Extracted entity: {entity}")
            
            # 2. Run raw vector search (without evidence gate)
            # Use search with search_evidence_min_score set to 0.0 or inspect internal candidates
            query_vector = search_svc.embedding_service.generate_embedding(q)
            raw_candidates = await search_svc.embedding_repo.search_by_vectors(
                session=db,
                query_vector=query_vector,
                user_id=None,
                top_k=20,
            )
            print(f" Raw pgvector candidates returned: {len(raw_candidates)}")
            
            for i, cand in enumerate(raw_candidates[:5]):
                mid = cand.get("memory_id")
                score = float(cand.get("similarity_score") or 0.0)
                mem_json = cand.get("memory_json") or {}
                corpus = _memory_text_corpus(mem_json)
                
                gate1_pass = score >= settings.search_evidence_min_score
                gate2_pass = passes_city_filter(mem_json, city) if city else True
                gate3_pass = passes_entity_filter(mem_json, entity, score) if entity else True
                
                print(f"   [{i+1}] ID={mid[:8]} Score={score:.3f}")
                print(f"       Corpus snippet: {corpus[:100]}...")
                print(f"       Gate 1 (Score >= {settings.search_evidence_min_score}): {gate1_pass}")
                if city:
                    print(f"       Gate 2 (City={city}): {gate2_pass}")
                if entity:
                    print(f"       Gate 3 (Entity={entity}): {gate3_pass}")
        break

if __name__ == "__main__":
    asyncio.run(diagnose())
