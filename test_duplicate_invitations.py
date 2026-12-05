import asyncio
import hashlib
import json
import subprocess
import uuid
import httpx

BASE_URL = "http://127.0.0.1:8002"

def get_otp_hash_from_db(email: str) -> str:
    cmd = [
        "/home/coeai/mindmesh_copy/mindmesh/postgres/bin/psql",
        "-U", "coeai",
        "-d", "mindmesh_copy",
        "-t", "-A",
        "-c", f"SELECT otp_hash FROM signup_verification_otps WHERE email = '{email}' ORDER BY created_at DESC LIMIT 1;"
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return res.stdout.strip()

def resolve_test_otp(email: str, otp_hash: str) -> str:
    salt = "mindmesh_signup_otp_salt_2026"
    for candidate in range(100000, 1000000):
        c_str = str(candidate)
        val = f"{salt}:{email.lower().strip()}:{c_str}"
        h = hashlib.sha256(val.encode("utf-8")).hexdigest()
        if h == otp_hash:
            return c_str
    raise ValueError("Failed to resolve OTP")

async def test_duplicate_invitations():
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=30.0) as client:
        print("Starting Duplicate Invitations & Inbox Verification on port 8002...")
        
        # 1. Create User 1 (Inviter)
        u1_uid = uuid.uuid4().hex[:8]
        u1_email = f"inviter_{u1_uid}@example.com"
        u1_name = f"inviter_{u1_uid}"
        test_pwd = "Password123!"
        
        await client.post("/api/v1/auth/signup/request-otp", json={
            "email": u1_email,
            "username": u1_name,
            "password": test_pwd
        })
        otp1 = resolve_test_otp(u1_email, get_otp_hash_from_db(u1_email))
        v1 = await client.post("/api/v1/auth/signup/verify-otp", json={"email": u1_email, "otp": otp1})
        token1 = v1.json()["access_token"]
        h1 = {"Authorization": f"Bearer {token1}"}
        print(f"[PASS] Created Inviter: {u1_name}")
        
        # 2. Create User 2 (Invitee)
        u2_uid = uuid.uuid4().hex[:8]
        u2_email = f"invitee_{u2_uid}@example.com"
        u2_name = f"invitee_{u2_uid}"
        await client.post("/api/v1/auth/signup/request-otp", json={
            "email": u2_email,
            "username": u2_name,
            "password": test_pwd
        })
        otp2 = resolve_test_otp(u2_email, get_otp_hash_from_db(u2_email))
        v2 = await client.post("/api/v1/auth/signup/verify-otp", json={"email": u2_email, "otp": otp2})
        token2 = v2.json()["access_token"]
        h2 = {"Authorization": f"Bearer {token2}"}
        print(f"[PASS] Created Invitee: {u2_name}")
        
        # 3. Create Group
        grp_res = await client.post("/api/v1/groups", headers=h1, json={
            "name": f"DupGroup_{u1_uid}",
            "description": "Test Duplicate Prevention Group"
        })
        assert grp_res.status_code == 201, f"Group creation failed: {grp_res.text}"
        group_id = grp_res.json()["id"]
        print(f"[PASS] Created Group: {group_id}")
        
        # 4. Test: Invite existing member (the group owner)
        self_inv = await client.post(f"/api/v1/groups/{group_id}/invitations", headers=h1, json={
            "invitee_email": u1_name,
            "role": "MEMBER"
        })
        print(f"Self-invite status: {self_inv.status_code}, response: {self_inv.json()}")
        assert self_inv.status_code == 400, f"Expected 400 for existing member, got {self_inv.status_code}"
        assert self_inv.json().get("detail") == "Already a group member", f"Unexpected detail: {self_inv.json()}"
        print("[PASS] Verified 'Already a group member' rejection!")
        
        # 5. First direct invitation to User 2 -> MUST SUCCEED (201)
        inv1 = await client.post(f"/api/v1/groups/{group_id}/invitations", headers=h1, json={
            "invitee_email": u2_name,
            "role": "MEMBER"
        })
        assert inv1.status_code == 201, f"First invite failed: {inv1.text}"
        print(f"[PASS] First direct invitation created successfully for {u2_name}")
        
        # 6. Second direct invitation to User 2 for same group -> MUST BE REJECTED (400)
        inv2 = await client.post(f"/api/v1/groups/{group_id}/invitations", headers=h1, json={
            "invitee_email": u2_name,
            "role": "MEMBER"
        })
        print(f"Duplicate invite status: {inv2.status_code}, response: {inv2.json()}")
        assert inv2.status_code == 400, f"Expected 400 for duplicate invitation, got {inv2.status_code}"
        assert inv2.json().get("detail") == "Invitation already pending", f"Unexpected detail: {inv2.json()}"
        print("[PASS] Verified 'Invitation already pending' rejection!")
        
        # 7. Check User 2 Inbox -> MUST CONTAIN EXACTLY ONE INVITATION FOR THIS GROUP
        inbox_res = await client.get("/api/v1/inbox/invitations", headers=h2)
        assert inbox_res.status_code == 200, f"Inbox fetch failed: {inbox_res.text}"
        inbox_items = inbox_res.json()
        matching = [item for item in inbox_items if item["group_id"] == group_id]
        print(f"Inbox matching items count: {len(matching)}")
        assert len(matching) == 1, f"Expected exactly 1 pending invitation in Inbox, found {len(matching)}"
        print("[PASS] Verified Inbox displays exactly ONE valid pending invitation for this group!")
        
        # 8. Check unread count
        unread_res = await client.get("/api/v1/inbox/unread-count", headers=h2)
        assert unread_res.status_code == 200, f"Unread count failed: {unread_res.text}"
        assert unread_res.json().get("unread_count") == 1, f"Expected unread_count=1, got {unread_res.json()}"
        print("[PASS] Verified Inbox unread count = 1!")
        
        # 9. Accept invitation
        inv_id = matching[0]["id"]
        accept_res = await client.post(f"/api/v1/inbox/invitations/{inv_id}/accept", headers=h2)
        assert accept_res.status_code == 200, f"Accept failed: {accept_res.text}"
        print("[PASS] Invitation accepted successfully from Inbox!")
        
        # 10. Re-check Inbox -> should be 0 pending for this group
        inbox_after = await client.get("/api/v1/inbox/invitations", headers=h2)
        matching_after = [item for item in inbox_after.json() if item["group_id"] == group_id]
        assert len(matching_after) == 0, f"Expected 0 pending after accept, got {len(matching_after)}"
        print("[PASS] Verified Inbox cleared after acceptance!")
        
        # 11. Now that User 2 is a member, re-inviting must return 'Already a group member'
        re_inv = await client.post(f"/api/v1/groups/{group_id}/invitations", headers=h1, json={
            "invitee_email": u2_name,
            "role": "MEMBER"
        })
        assert re_inv.status_code == 400, f"Expected 400 for already member: {re_inv.text}"
        assert re_inv.json().get("detail") == "Already a group member", f"Unexpected detail: {re_inv.json()}"
        print("[PASS] Verified 'Already a group member' after joining!")

        print("\n" + "=" * 70)
        print("ALL DUPLICATE INVITATION & INBOX TESTS 100% PASSED ON PORT 8002!")
        print("=" * 70)

if __name__ == "__main__":
    asyncio.run(test_duplicate_invitations())
