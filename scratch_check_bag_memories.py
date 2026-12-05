import asyncio
import os
import sys

# Ensure backend root is in sys.path
sys.path.insert(0, "/home/coeai/mindmesh_copy/mindmesh/backend/phase1_text_to_json_ingestion")

from app.database.connection.session import async_session_factory
from sqlalchemy import select, text

async def check_memories():
    async with async_session_factory() as session:
        res = await session.execute(text("SELECT id, summary FROM phase1_outputs WHERE summary ILIKE '%bag%' OR summary ILIKE '%hrx%' LIMIT 10;"))
        rows = res.fetchall()
        print("Bag/HRX memories count:", len(rows))
        for r in rows:
            print("Row:", r)

asyncio.run(check_memories())
