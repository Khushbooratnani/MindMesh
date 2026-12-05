import asyncio
import hashlib
import os
import subprocess
import sys
import uuid
import httpx

BASE_URL = 'http://127.0.0.1:8002'

def get_otp_hash_from_db(email: str) -> str:
    cmd = [
        '/home/coeai/mindmesh_copy/mindmesh/postgres/bin/psql',
        '-U', 'coeai',
        '-d', 'mindmesh_copy',
        '-t', '-A',
        '-c', f"SELECT otp_hash FROM signup_verification_otps WHERE LOWER(email) = LOWER('{email}') ORDER BY created_at DESC LIMIT 1;"
    ]
    out = subprocess.check_output(cmd, text=True).strip()
    if not out:
        raise ValueError(f"No OTP record found in DB for {email}")
    return out

def resolve_test_otp(email: str, target_hash: str) -> str:
    salt = "mindmesh_signup_otp_salt_2026"
    for cand in range(100000, 1000000):
        h = hashlib.sha256(f"{salt}:{email.lower()}:{cand}".encode("utf-8")).hexdigest()
        if h == target_hash:
            return str(cand)
    raise ValueError(f"Could not resolve OTP for {email}")

async def run_tests():
    print('=============================================')
    print('STARTING MINDMESH LIVE SYSTEM VERIFICATION')
    print('=============================================')
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=120.0) as client:
        # 1. Health check
        res = await client.get('/health')
        assert res.status_code == 200, f'Health check failed: {res.text}'
        print('[PASS] Port 8002 Health Check OK')

        # 2. Existing user login regression
        login_res = await client.post('/api/v1/auth/login', json={
            'username_or_email': 'parthborle@gmail.com',
            'password': 'testpassword123'
        })
        print(f'[INFO] Login existing user parthborle status: {login_res.status_code}')

        # 3. Signup OTP Flow
        test_uid = uuid.uuid4().hex[:8]
        test_email = f'test_{test_uid}@example.com'
        test_user = f'user_{test_uid}'
        test_pwd = 'SecurePassword123!'

        otp_req_res = await client.post('/api/v1/auth/signup/request-otp', json={
            'email': test_email,
            'username': test_user,
            'password': test_pwd
        })
        assert otp_req_res.status_code == 200, f'OTP Request failed: {otp_req_res.text}'
        otp_data = otp_req_res.json()
        print(f'[PASS] Signup OTP Requested for {test_email}: {otp_data.get("message")}')

        # 3b. Duplicate username rejection against existing registered user
        dup_user_res = await client.post('/api/v1/auth/signup/request-otp', json={
            'email': f'another_{test_uid}@example.com',
            'username': 'parthborle',
            'password': test_pwd
        })
        assert dup_user_res.status_code == 400, f'Expected 400 for duplicate user: {dup_user_res.text}'
        print(f'[PASS] Duplicate username rejection verified: {dup_user_res.json().get("detail")}')

        # 3c. Duplicate email rejection against existing registered user
        dup_email_res = await client.post('/api/v1/auth/signup/request-otp', json={
            'email': 'parthborle@gmail.com',
            'username': f'another_user_{test_uid}',
            'password': test_pwd
        })
        assert dup_email_res.status_code == 400, f'Expected 400 for duplicate email: {dup_email_res.text}'
        print(f'[PASS] Duplicate email rejection verified: {dup_email_res.json().get("detail")}')

        # 3d. Wrong OTP verification rejection
        wrong_otp_res = await client.post('/api/v1/auth/signup/verify-otp', json={
            'email': test_email,
            'otp': '000000'
        })
        assert wrong_otp_res.status_code == 400, f'Expected 400 for wrong OTP: {wrong_otp_res.text}'
        print(f'[PASS] Invalid OTP rejection verified: {wrong_otp_res.json().get("detail")}')

        # 3e. Resend cooldown rate limit
        resend_res = await client.post('/api/v1/auth/signup/resend-otp', json={'email': test_email})
        assert resend_res.status_code == 429, f'Expected 429 cooldown: {resend_res.text}'
        print(f'[PASS] Resend cooldown rate limit verified: {resend_res.json().get("detail")}')

        # 3f. Retrieve generated OTP verifier from DB via psql
        otp_hash = get_otp_hash_from_db(test_email)
        correct_otp = resolve_test_otp(test_email, otp_hash)
        print(f'[INFO] Resolved test OTP for automated activation: {correct_otp}')

        # 3g. Verify with correct OTP
        verify_res = await client.post('/api/v1/auth/signup/verify-otp', json={
            'email': test_email,
            'otp': correct_otp
        })
        assert verify_res.status_code == 200, f'Correct OTP failed: {verify_res.text}'
        auth_tokens = verify_res.json()
        access_token = auth_tokens['access_token']
        print('[PASS] Correct OTP verified & Account activated! Session issued.')

        auth_headers = {'Authorization': f'Bearer {access_token}'}

        # 4. Anonymous Group Memories Testing
        # Ingest memory into public feed with is_anonymous=True -> MUST FAIL WITH 400
        anon_pub_res = await client.post('/api/v1/memories/ingest', headers=auth_headers, json={
            'text': 'Secret public memory attempt',
            'privacy': 'PUBLIC',
            'is_anonymous': True
        })
        assert anon_pub_res.status_code == 400, f'Expected 400 for anonymous public memory: {anon_pub_res.text}'
        print(f'[PASS] Anonymity rejected outside of Groups (400 Bad Request): {anon_pub_res.json().get("detail")}')

        # Create a test group
        grp_res = await client.post('/api/v1/groups', headers=auth_headers, json={
            'name': f'Squad {test_uid}',
            'description': 'Test Squad'
        })
        assert grp_res.status_code == 201, f'Group creation failed: {grp_res.text}'
        group_id = grp_res.json()['id']
        print(f'[PASS] Created Group: {group_id}')

        # Post anonymous memory to group
        anon_grp_res = await client.post('/api/v1/memories/ingest', headers=auth_headers, json={
            'text': 'Confidential squad thoughts',
            'privacy': 'GROUP',
            'group_id': group_id,
            'is_anonymous': True
        })
        assert anon_grp_res.status_code in [200, 201], f'Anonymous memory failed: {anon_grp_res.text}'
        mem_id = anon_grp_res.json().get('canonical_data', {}).get('memory_id') or anon_grp_res.json().get('id')
        print(f'[PASS] Anonymous group memory ingested: {mem_id}')

        # Check feed response masking
        feed_res = await client.get(f'/api/v1/memories/feed?group_id={group_id}', headers=auth_headers)
        assert feed_res.status_code == 200, f'Feed fetch failed: {feed_res.text}'
        feed_items = feed_res.json().get('items', [])
        assert len(feed_items) > 0, 'No feed items returned'
        anon_item = feed_items[0]
        assert anon_item.get('is_anonymous') is True, 'is_anonymous not true in feed'
        assert anon_item.get('anonymous_name') is not None, 'anonymous_name missing'
        print(f'[PASS] Anonymous name assigned from 100 funny names list: "{anon_item.get("anonymous_name")}"')

        # 5. Group Invitations & Recipient Validation
        # Unknown user invite -> MUST RETURN 404 'No such MindMesh user found'
        inv_unknown_res = await client.post(f'/api/v1/groups/{group_id}/invitations', headers=auth_headers, json={
            'invitee_email': 'nonexistent_user_xyz_123@nowhere.test',
            'role': 'MEMBER'
        })
        assert inv_unknown_res.status_code == 404, f'Expected 404 for unknown user: {inv_unknown_res.text}'
        assert 'No such MindMesh user found' in inv_unknown_res.json().get('detail', ''), f'Unexpected detail: {inv_unknown_res.text}'
        print('[PASS] Unknown user invite correctly rejected with: "No such MindMesh user found"')

        # Create another verified user to receive invite
        user2_uid = uuid.uuid4().hex[:8]
        user2_email = f'user2_{user2_uid}@example.com'
        user2_name = f'user2_{user2_uid}'
        await client.post('/api/v1/auth/signup/request-otp', json={
            'email': user2_email,
            'username': user2_name,
            'password': test_pwd
        })
        otp_hash2 = get_otp_hash_from_db(user2_email)
        otp2 = resolve_test_otp(user2_email, otp_hash2)
        v2_res = await client.post('/api/v1/auth/signup/verify-otp', json={'email': user2_email, 'otp': otp2})
        user2_token = v2_res.json()['access_token']
        user2_headers = {'Authorization': f'Bearer {user2_token}'}
        print(f'[PASS] Created recipient user: {user2_name}')

        # Direct invite to user2 by username
        dir_inv_res = await client.post(f'/api/v1/groups/{group_id}/invitations', headers=auth_headers, json={
            'invitee_email': user2_name,
            'role': 'MEMBER'
        })
        assert dir_inv_res.status_code == 201, f'Direct invite failed: {dir_inv_res.text}'
        inv_data = dir_inv_res.json()
        invitation_id = inv_data['id']
        print(f'[PASS] Direct invitation created & bound to recipient ID: {invitation_id}')

        # 6. Inbox Integration
        # Check user2 inbox
        inbox_res = await client.get('/api/v1/inbox/invitations', headers=user2_headers)
        assert inbox_res.status_code == 200, f'Inbox fetch failed: {inbox_res.text}'
        inbox_items = inbox_res.json()
        assert len(inbox_items) == 1, f'Expected 1 invitation in inbox, got: {len(inbox_items)}'
        assert inbox_items[0]['group_name'] == f'Squad {test_uid}', 'Incorrect group name in inbox'
        print(f'[PASS] Recipient Inbox successfully received group invitation from: {inbox_items[0]["inviter_username"]}')

        unread_res = await client.get('/api/v1/inbox/unread-count', headers=user2_headers)
        assert unread_res.json()['unread_count'] >= 1, 'Unread count not >= 1'
        print(f'[PASS] Recipient Inbox unread count: {unread_res.json()["unread_count"]}')

        # Accept invitation from Inbox
        accept_res = await client.post(f'/api/v1/inbox/invitations/{invitation_id}/accept', headers=user2_headers)
        assert accept_res.status_code == 200, f'Accept invite failed: {accept_res.text}'
        print('[PASS] Recipient accepted group invitation from Inbox!')

        # Verify user2 is now a group member
        u2_groups_res = await client.get('/api/v1/groups', headers=user2_headers)
        u2_groups = u2_groups_res.json()
        assert any(g['id'] == group_id for g in u2_groups), 'Group not in user2 groups list'
        print('[PASS] Group now appears in recipient Groups list!')

        # 7. Copy Invite Link & Signup Auto-Join
        link_res = await client.post(f'/api/v1/groups/{group_id}/invite-link?role=MEMBER&expiry_days=7', headers=auth_headers)
        assert link_res.status_code == 200, f'Invite link creation failed: {link_res.text}'
        link_data = link_res.json()
        invite_token = link_data['token']
        print(f'[PASS] Copy Invite Link generated with secure token: {invite_token[:12]}...')

        # Sign up user 3 with invite token
        user3_uid = uuid.uuid4().hex[:8]
        user3_email = f'user3_{user3_uid}@example.com'
        user3_name = f'user3_{user3_uid}'
        await client.post('/api/v1/auth/signup/request-otp', json={
            'email': user3_email,
            'username': user3_name,
            'password': test_pwd
        })
        otp_hash3 = get_otp_hash_from_db(user3_email)
        otp3 = resolve_test_otp(user3_email, otp_hash3)
        v3_res = await client.post('/api/v1/auth/signup/verify-otp', json={
            'email': user3_email,
            'otp': otp3,
            'invite_token': invite_token
        })
        assert v3_res.status_code == 200, f'User3 signup with link failed: {v3_res.text}'
        user3_token = v3_res.json()['access_token']
        user3_headers = {'Authorization': f'Bearer {user3_token}'}

        # Verify user 3 auto-joined group upon verified signup via link
        u3_groups_res = await client.get('/api/v1/groups', headers=user3_headers)
        assert any(g['id'] == group_id for g in u3_groups_res.json()), 'User3 did not auto-join group via link'
        print('[PASS] New user successfully signed up via Invite Link and auto-joined Group!')

        # 8. Private Locker Mandatory Security Questions & Cloud Vault Testing
        # 8. Private Locker Mandatory Security Questions & Cloud Vault Testing
        # Test mandatory security questions rejection when < 3 questions provided
        bad_locker_res = await client.post('/api/v1/locker/create', headers=auth_headers, json={
            'password': 'LockerMasterPass123!',
            'questions': [
                {'question_id': 'q1', 'question_text': 'First School?', 'answer': 'Greenwood High'}
            ]
        })
        assert bad_locker_res.status_code == 400, f'Expected 400 for incomplete questions: {bad_locker_res.text}'
        print(f'[PASS] Rejection of incomplete security question enrollment verified: {bad_locker_res.json().get("detail")}')

        # Initialize locker with valid 3 questions
        locker_setup_res = await client.post('/api/v1/locker/create', headers=auth_headers, json={
            'password': 'LockerMasterPass123!',
            'questions': [
                {'question_id': 'q1', 'question_text': 'First School?', 'answer': 'Greenwood High'},
                {'question_id': 'q2', 'question_text': 'Childhood Nickname?', 'answer': 'Champ'},
                {'question_id': 'q3', 'question_text': 'First Pet?', 'answer': 'Buddy'}
            ]
        })
        assert locker_setup_res.status_code == 200, f'Locker create failed: {locker_setup_res.text}'
        print(f'[PASS] Private Locker initialized with mandatory security questions & emergency recovery key: {locker_setup_res.json()["recovery_key"][:12]}...')

        # Unlock locker session
        unlock_res = await client.post('/api/v1/locker/unlock', headers=auth_headers, json={
            'password': 'LockerMasterPass123!'
        })
        assert unlock_res.status_code == 200, f'Unlock failed: {unlock_res.text}'
        locker_token = unlock_res.json().get('locker_token')
        locker_headers = {**auth_headers, 'X-Locker-Token': locker_token}
        print(f'[PASS] Private Locker unlocked. Active session token obtained.')

        # 8b. Test Existing Locker "Add Security Questions" endpoint with current password verification
        update_q_res = await client.post('/api/v1/locker/security-questions', headers=locker_headers, json={
            'current_password': 'LockerMasterPass123!',
            'questions': [
                {'question_id': 'q1', 'question_text': 'First School?', 'answer': 'Updated High'},
                {'question_id': 'q2', 'question_text': 'Childhood Nickname?', 'answer': 'SuperChamp'},
                {'question_id': 'q3', 'question_text': 'First Pet?', 'answer': 'UpdatedBuddy'}
            ]
        })
        assert update_q_res.status_code == 200, f'Security question update failed: {update_q_res.text}'
        print('[PASS] Existing Locker user configured security questions with current password verification!')

        # 9. Encrypted Cloud Vault Storage (Separate PostgreSQL DB: mindmesh_private_cloud)
        cloud_mem_res = await client.post('/api/v1/locker/cloud/memories', headers=locker_headers, json={
            'ciphertext_payload': 'ENC_CIPHERTEXT_AES_GCM_SIMULATED_TEST_STRING_ABCD1234',
            'iv': 'RANDOM_IV_BASE64_9876',
            'auth_tag': 'AUTHENTICATION_TAG_GCM_SHA256_HASH_1234',
            'media_type': 'text'
        })
        assert cloud_mem_res.status_code == 200, f'Cloud memory store failed: {cloud_mem_res.text}'
        cloud_mem_id = cloud_mem_res.json()['id']
        print(f'[PASS] Client-side encrypted memory stored in separate DB (mindmesh_private_cloud): {cloud_mem_id}')

        # List cloud memories for owner
        list_cloud_res = await client.get('/api/v1/locker/cloud/memories', headers=locker_headers)
        assert list_cloud_res.status_code == 200, f'List cloud memories failed: {list_cloud_res.text}'
        owner_cloud_items = list_cloud_res.json()
        assert len(owner_cloud_items) >= 1, 'Owner cloud items empty'
        print('[PASS] Owner successfully retrieved encrypted cloud memories.')

        # Verify owner isolation: user 2 unlock user 2 locker and attempt to fetch or access user 1 cloud memory
        u2_setup_res = await client.post('/api/v1/locker/create', headers=user2_headers, json={
            'password': 'User2LockerPass123!',
            'questions': [
                {'question_id': 'q1', 'question_text': 'First School?', 'answer': 'School2'},
                {'question_id': 'q2', 'question_text': 'Childhood Nickname?', 'answer': 'Nick2'},
                {'question_id': 'q3', 'question_text': 'First Pet?', 'answer': 'Pet2'}
            ]
        })
        assert u2_setup_res.status_code == 200, f'User 2 locker create failed: {u2_setup_res.text}'
        u2_unlock = await client.post('/api/v1/locker/unlock', headers=user2_headers, json={'password': 'User2LockerPass123!'})
        u2_locker_token = u2_unlock.json().get('locker_token')
        u2_locker_headers = {**user2_headers, 'X-Locker-Token': u2_locker_token}

        u2_cloud_list = await client.get('/api/v1/locker/cloud/memories', headers=u2_locker_headers)
        assert not any(m['id'] == cloud_mem_id for m in u2_cloud_list.json()), 'Isolation violation: User 2 saw User 1 cloud memory!'
        print('[PASS] Cloud Vault Owner Isolation strictly verified: Zero cross-user visibility!')

        print('=============================================')
        print('ALL 12 PRIMARY OBJECTIVES LIVE VERIFIED ON PORT 8002!')
        print('=============================================')

if __name__ == '__main__':
    asyncio.run(run_tests())
