import asyncio
import sys
sys.path.insert(0, "/home/coeai/mindmesh_copy/mindmesh/backend/phase1_text_to_json_ingestion")
from app.database.connection.session import get_db_session
from app.database.models.user import SignupVerificationOtpModel, PasswordResetOtpModel
from sqlalchemy import select

async def main():
    async for db in get_db_session():
        print("--- LATEST SIGNUP OTPS ---")
        st = select(SignupVerificationOtpModel).order_by(SignupVerificationOtpModel.created_at.desc()).limit(5)
        res = await db.execute(st)
        for r in res.scalars():
            print(f"ID={r.id}, Email={r.email}, User={r.username}, Created={r.created_at}, Verified={r.verified}, Attempts={r.attempts}")

        print("\n--- LATEST PASSWORD RESET OTPS ---")
        st2 = select(PasswordResetOtpModel).order_by(PasswordResetOtpModel.created_at.desc()).limit(5)
        res2 = await db.execute(st2)
        for r in res2.scalars():
            print(f"ID={r.id}, Email={r.email}, Created={r.created_at}, Verified={r.verified}, Used={r.used}")
        break

if __name__ == "__main__":
    asyncio.run(main())
