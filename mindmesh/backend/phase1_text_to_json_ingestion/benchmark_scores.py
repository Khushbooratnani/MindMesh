import asyncio
from app.database.connection.session import get_session_maker
from app.services.embedding_service import EmbeddingService
from app.database.repositories.phase2_embedding_repo import Phase2EmbeddingRepository

async def main():
    embedder = EmbeddingService()
    sessionmaker = get_session_maker()
    repo = Phase2EmbeddingRepository()

    queries = [
        "Suggest games",
        "What did I say about RDR2?",
        "Suggest lipstick",
        "What lipstick did I mention?",
        "I want a college bag",
        "Suggest bags",
        "Suggest cafes in Dehradun",
        "What did I do yesterday?",
        "Tell me about Arthur Morgan",
        "Red Dead Redemption",
    ]

    async with sessionmaker() as session:
        for q in queries:
            print(f"\n=======================================================")
            print(f"QUERY: '{q}'")
            print(f"=======================================================")
            vec = embedder.generate_embedding(q)
            results = await repo.search_by_vectors(
                query_vector=vec,
                user_id="U_DEVELOPMENT",
                content_weight=0.5,
                context_weight=0.5,
                top_k=6,
                locker_session_valid=False,
                session=session,
            )
            for r in results:
                content = (r.get("memory_payload") or {}).get("content") or {}
                summary = str(content.get("summary") or "")[:70]
                raw = str(content.get("raw_text") or "")[:70]
                print(f"  [{r['memory_id']}] sim={r['similarity_score']:.4f} (cnt={r['content_score']:.4f}, ctx={r['context_score']:.4f}) | {summary or raw}")

if __name__ == "__main__":
    asyncio.run(main())
