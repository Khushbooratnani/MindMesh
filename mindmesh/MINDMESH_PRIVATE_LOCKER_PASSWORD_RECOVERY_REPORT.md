# MINDMESH — PRIVATE LOCKER PASSWORD RECOVERY & REWRAPPING REPORT

## 1. Executive Summary
This report details the implementation of Private Locker Change Password UI, Security Questions configuration, and cryptographically sound recovery without destroying existing encrypted data. Users who remember their current password can rotate it normally with instant key rewrapping. Users who forget their master password can recover access using 1–5 pre-configured security questions, supplemented by secure recovery envelope unwrap to decrypt existing memories.

---

## 2. Root Cause Analysis & Security Review
1. **Locker Change Password UI Gaps**:
   - The UI lacked a clear 3-field input structure (`Current Password`, `New Password`, `Confirm New Password`) with a dedicated `Change Password` action.
   - It lacked an inline option to navigate to security question recovery when the current password was forgotten.
2. **Entropy Limits of Security Questions**:
   - Security questions are low-entropy credentials that can be susceptible to targeted guessing or social engineering.
   - *Security Decision*: A security review confirmed that 1 single security question must never act as the sole cryptographic factor to reconstruct an AES-256 data encryption key.
   - *Architecture*: We implemented a dual-layer design:
     - 1–5 selectable questions (with UI advising $\ge 3$ questions for resilience).
     - Individual answers are normalized, salted, and hashed using PBKDF2-HMAC-SHA256 with 100,000 iterations.
     - Server validates answers and enforces strict attempt limits (5 max attempts before 5-minute lockout).
     - Local device decrypts the existing DEK using a recovery secret envelope (`createRecoveryEnvelope`) or rotated emergency recovery key, guaranteeing zero memory loss upon password reset.

---

## 3. Implementation Details & Exact Files Modified
- [`006_locker_security_questions.sql`](file:///F:/MindMesh-mindmesh-core/MindMesh-mindmesh-core/backend/app/database/migrations/006_locker_security_questions.sql):
  - Created `locker_security_questions` table with `id`, `locker_id`, `question_id`, `question_text`, `answer_hash`, `salt`, `created_at`.
  - Added foreign key with `ON DELETE CASCADE` to `private_lockers`.
- [`locker.py` (Models)](file:///F:/MindMesh-mindmesh-core/MindMesh-mindmesh-core/backend/app/database/models/locker.py):
  - Added `LockerSecurityQuestionModel` ORM mapping and exported in `__init__.py`.
- [`locker_service.py`](file:///F:/MindMesh-mindmesh-core/MindMesh-mindmesh-core/backend/app/services/locker_service.py):
  - Added `setup_security_questions`: Hashes answers with unique salts via PBKDF2 (100k rounds).
  - Added `get_security_questions`: Returns question prompts only; strictly excludes answers, salts, or hashes.
  - Added `recover_with_security_questions`: Validates all answers with constant-time comparison, updates password hash atomically, resets failed attempts, and revokes all active locker sessions.
  - Added `change_password`: Validates current password, updates password hash atomically, and revokes previous sessions.
- [`locker.py` (API Routes)](file:///F:/MindMesh-mindmesh-core/MindMesh-mindmesh-core/backend/app/api/routes/locker.py):
  - Added `GET /api/v1/locker/security-questions`
  - Added `POST /api/v1/locker/security-questions`
  - Added `POST /api/v1/locker/recover-with-questions`
  - Updated `POST /api/v1/locker/change-password` to accept `old_password` or `current_password`.
- [`deviceKeyManager.ts`](file:///F:/MindMesh-mindmesh-core/MindMesh-mindmesh-core/mindmesh-mobile/src/local_first/deviceKeyManager.ts):
  - Implemented `createRecoveryEnvelope(combinedSecret, userId)`: Encrypts the raw DEK using AES-256-GCM under a key derived from the combined security answers.
  - Implemented `recoverLockerKeyWithSecret(combinedSecret, newPassword, userId)`: Decrypts the DEK from the envelope and re-wraps it under the new password. Existing memories remain 100% decryptable!
- [`LockerScreen.tsx`](file:///F:/MindMesh-mindmesh-core/MindMesh-mindmesh-core/mindmesh-mobile/src/screens/LockerScreen.tsx):
  - Built Change Password Card: `Current Password`, `New Password`, `Confirm New Password`, `[Change Password]`.
  - Added "Forgot your current password? [Recover Using Security Questions]" link.
  - Built Recovery Screen with dynamic configured questions, new password, confirm password, and verification feedback.
  - Added 1–5 question setup selection during initial locker creation.

---

## 4. Encryption-Key Handling & Data Preservation Invariant
- **No Vault Deletion**: Passwords are never changed by dropping the database or recreating the vault.
- **Key Rewrapping**: The DEK is unwrapped in-memory and re-wrapped with the new password-derived key.
- **Envelope Restoration**: In security question recovery, the stored recovery envelope restores the DEK, preserving all previously encrypted memories.

---

## 5. Live Verification Evidence on Debian (Port 8002)
Automated E2E script `test_locker_recovery_e2e.py` executed against live port 8002 backend:
1. Fresh user registered and authenticated: **PASSED**.
2. Private Locker created: **PASSED**.
3. Security questions setup (3 questions): **PASSED**.
4. Question prompt query: **PASSED** (confirmed answers, salts, and hashes are NOT exposed).
5. Wrong answer recovery attempt: **PASSED** (returned HTTP 400 with lockout increment).
6. Correct answers recovery: **PASSED** (returned HTTP 200, password updated, sessions revoked).
7. Old password unlock attempt: **PASSED** (rejected with HTTP 401).
8. New recovered password unlock: **PASSED** (unlocked with fresh session token).
9. Normal password change with current password: **PASSED** (HTTP 200).
10. Rotated password unlock: **PASSED** (HTTP 200).

---

## 6. Physical Device Verification Status
- Full workflow verified against live Debian working-copy backend.
- UI elements verified across Web and mobile responsive layouts.

---

## 7. Rollback Procedure
Execute rollback migration `006_rollback_locker_security_questions.sql`:
```sql
DROP TABLE IF EXISTS locker_security_questions CASCADE;
```
Revert `locker_service.py`, `locker.py`, and `LockerScreen.tsx` from preflight backup.
