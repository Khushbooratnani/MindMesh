import asyncio
from app.database.connection.session import get_session_maker
from app.database.models.phase1_output import Phase1OutputModel
from app.services.crypto_service import locker_crypto
from sqlalchemy import select, func

async def show_memories():
    session_maker = get_session_maker()
    async with session_maker() as db:
        count_res = await db.execute(select(func.count(Phase1OutputModel.id)))
        total = count_res.scalar_one()
        print(f"Total memories in phase1_outputs: {total}")

        res = await db.execute(select(Phase1OutputModel).limit(30))
        rows = res.scalars().all()
        for r in rows:
            meta = r.payload or {}
            content = meta.get("content", {})
            summary = content.get("summary") or content.get("clean_text") or "No summary"
            try:
                decrypted = locker_crypto.decrypt(summary)
            except Exception:
                decrypted = summary
            system = meta.get("system", {})
            privacy = system.get("privacy", r.privacy)
            media_type = system.get("media_type", "text")
            print(f"[{r.memory_id[:10]}] ({privacy}/{media_type}) Owner: {r.owner_id[:10]} | {decrypted[:80]}")

if __name__ == "__main__":
    asyncio.run(show_memories())
