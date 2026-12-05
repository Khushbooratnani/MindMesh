import asyncio
import sys
sys.path.insert(0, "/home/coeai/mindmesh_copy/mindmesh/backend/phase1_text_to_json_ingestion")
from app.database.connection.session import get_db_session
from sqlalchemy import text

async def main():
    async for db in get_db_session():
        res = await db.execute(text("""
            SELECT table_name 
            FROM information_schema.tables 
            WHERE table_schema = 'public' 
            ORDER BY table_name;
        """))
        print("TABLES:")
        for r in res.fetchall():
            print(" -", r[0])
            
        print("\nUSERS TABLE COLUMNS:")
        res2 = await db.execute(text("""
            SELECT column_name, data_type, is_nullable 
            FROM information_schema.columns 
            WHERE table_name = 'users' 
            ORDER BY ordinal_position;
        """))
        for r in res2.fetchall():
            print(f" - {r[0]}: {r[1]} (nullable={r[2]})")
        break

if __name__ == "__main__":
    asyncio.run(main())
