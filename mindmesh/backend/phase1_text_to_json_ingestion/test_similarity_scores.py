import asyncio
from app.services.authz_service import AuthorizationService
from app.database.repositories.phase2_embedding_repo import Phase2EmbeddingRepository
from app.database.connection.session import get_session_maker
from app.services.embedding_service import EmbeddingService

TEST_QUERIES = [
    ("Suggest games", "M_ca1d9ad65ca54d289d5d6f5851c217c3"),
    ("What did I say about RDR2?", "M_ca1d9ad65ca54d289d5d6f5851c217c3"),
    ("Red Dead Redemption 2", "M_ca1d9ad65ca54d289d5d6f5851c217c3"),
    ("Suggest lipstick", "M_a45c53fd722944538b40b3b82d65596b"),
    ("MAC lipstick", "M_a45c53fd722944538b40b3b82d65596b"),
    ("What lipstick did I mention?", "M_a45c53fd722944538b40b3b82d65596b"),
    ("I want a college bag", "M_bc35a857814e4886958e64f7789e8e58"),
    ("Suggest cafes in Dehradun", "M_33be4e2eae9c451391e59f95565467f7"),
    ("Perfume", "M_85276adbffbd43abb54b258b2c659920"),
    ("Shoes", "M_5ddea4d37df440fa8018d341b35b53cf"),
    ("Activa accident", "M_cd491eacae0a4f92a50cb92496ad981a"),
]

async def test_thresholds():
    session_maker = get_session_maker()
    async with session_maker() as db:
        embed_repo = Phase2EmbeddingRepository(db)
        embed_service = EmbeddingService()
        
        print("=== EVALUATING SIMILARITY SCORES FOR TARGET MEMORIES ===")
        for query, expected_id in TEST_QUERIES:
            emb = embed_service.generate_embedding(query)
            # Fetch raw top 15 from pgvector without any threshold
            raw_cands = await embed_repo.search_by_vectors(
                query_vector=emb,
                top_k=25,
                content_weight=0.5,
                context_weight=0.5,
            )
            print(f"\nQUERY: '{query}' (Expected target: {expected_id[:12]})")
            target_found = False
            for idx, c in enumerate(raw_cands[:8]):
                mid = str(c.get("memory_id", ""))
                score = c.get("similarity_score", 0.0)
                is_target = expected_id in mid
                if is_target:
                    target_found = True
                flag = "--> [TARGET]" if is_target else "    "
                summary = (c.get("memory_json", {}).get("content", {}).get("summary") or "")[:50]
                print(f"{flag} Rank {idx+1}: score={score:.4f} | {mid[:12]} | {summary}")
            if not target_found:
                # Search rest of candidates
                for idx, c in enumerate(raw_cands[8:], start=9):
                    mid = str(c.get("memory_id", ""))
                    score = c.get("similarity_score", 0.0)
                    if expected_id in mid:
                        print(f"--> [TARGET FOUND AT RANK {idx}]: score={score:.4f} | {mid[:12]}")
                        target_found = True
                        break
            if not target_found:
                print(f"!!! [TARGET NOT IN TOP 15]")

if __name__ == "__main__":
    asyncio.run(test_thresholds())
