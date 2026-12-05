import asyncio
import json
import sys
from datetime import datetime

sys.path.insert(0, "/home/coeai/mindmesh_copy/mindmesh/backend/phase1_text_to_json_ingestion")
from app.database.connection.session import get_db_session
from sqlalchemy import text

def serialize(val):
    if isinstance(val, datetime):
        return val.isoformat()
    return val

async def backup():
    backup_data = {}
    async for db in get_db_session():
        for table in ["users", "user_sessions", "signup_verification_otps", "password_reset_otps"]:
            res = await db.execute(text(f"SELECT * FROM {table};"))
            cols = res.keys()
            rows = [dict(zip(cols, [serialize(v) for v in r])) for r in res.fetchall()]
            backup_data[table] = rows
            print(f"Backed up {len(rows)} rows from {table}")
        break
        
    out_path = "/home/coeai/mindmesh_copy/backups/pre_oauth_20261030/auth_backup.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(backup_data, f, indent=2)
    print(f"SUCCESS: Database backup written to {out_path}")

if __name__ == "__main__":
    asyncio.run(backup())
