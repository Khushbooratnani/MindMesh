import asyncio
import sys
from pathlib import Path

sys.path.insert(0, "/home/coeai/mindmesh_copy/mindmesh/backend/phase1_text_to_json_ingestion")
from app.database.connection.session import get_async_engine
from sqlalchemy import text

async def main():
    engine = get_async_engine()
    print("Applying Migration 011 to mindmesh_copy...")
    
    mig_path = Path("/home/coeai/mindmesh_copy/mindmesh/backend/phase1_text_to_json_ingestion/app/database/migrations/011_user_oauth_identities.sql")
    raw_sql = mig_path.read_text(encoding="utf-8")
    
    statements = [stmt.strip() for stmt in raw_sql.split(";") if stmt.strip()]
    
    async with engine.begin() as conn:
        res = await conn.execute(text("SELECT version FROM schema_migrations WHERE version = '011';"))
        row = res.fetchone()
        if row:
            print("Migration 011 is already recorded in schema_migrations.")
        else:
            for s in statements:
                print("Executing statement...")
                await conn.execute(text(s))
            await conn.execute(text("""
                INSERT INTO schema_migrations (version, filename, applied_at)
                VALUES ('011', '011_user_oauth_identities.sql', CURRENT_TIMESTAMP);
            """))
            print("SUCCESS: Migration 011 applied and recorded in schema_migrations.")

if __name__ == "__main__":
    asyncio.run(main())
