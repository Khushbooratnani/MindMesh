import asyncio
from app.database.connection.session import get_session_maker
from app.database.models.phase1_output import Phase1OutputModel
from app.services.crypto_service import locker_crypto
from sqlalchemy import select

async def search_all():
    session_maker = get_session_maker()
    async with session_maker() as db:
        res = await db.execute(select(Phase1OutputModel))
        rows = res.scalars().all()
        print(f"Total rows: {len(rows)}")
        keywords = ['game', 'rdr', 'red dead', 'lipstick', 'mac', 'bag', 'shoe', 'perfume', 'cafe', 'coffee', 'activa', 'accident', 'hrx']
        found = {kw: [] for kw in keywords}
        for r in rows:
            meta = r.payload or {}
            c = meta.get("content", {})
            text = ((c.get("summary") or "") + " " + (c.get("clean_text") or "") + " " + (c.get("raw_text") or "")).lower()
            try:
                dec = locker_crypto.decrypt(text)
            except Exception:
                dec = text
            for kw in keywords:
                if kw in dec:
                    found[kw].append((r.memory_id, dec[:80].replace("\n", " ")))
        for kw, items in found.items():
            print(f"=== KEYWORD: {kw} (count={len(items)}) ===")
            for mid, snippet in items[:3]:
                print(f"  [{mid}] {snippet}")

if __name__ == "__main__":
    asyncio.run(search_all())
