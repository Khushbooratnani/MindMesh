# MINDMESH — DIRECT DEBIAN DEPLOYMENT VERIFICATION

## 1. Deployment Target Environment
- **Server**: `coeai@10.9.11.238` (Authorized Debian Working-Copy Server)
- **Authorized Backend**: `/home/coeai/mindmesh_copy/mindmesh/backend/phase1_text_to_json_ingestion`
- **Authorized Frontend**: `/home/coeai/mindmesh_copy/mindmesh/mindmesh-mobile`
- **Active Working Backend Port**: `8002` (PID 410600)
- **Active Core Database**: `mindmesh_copy` (PostgreSQL 5432)
- **Active Locker Auth Database**: `mindmesh_locker_auth` (PostgreSQL 5432)
- **Protected Original (Strictly Untouched)**: `/home/coeai/mindmesh`, Port `8001`, Database `mindmesh`
- **GitHub Status**: Strict isolation maintained; zero commits pushed.

---

## 2. Preflight & Change Summary
- **Source Backup**: Created `/home/coeai/mindmesh_copy/backups/backup_20261029_preflight` on Debian.
- **Migration Executed**: `006_locker_security_questions.sql` on `mindmesh_copy` following explicit user authorization.
- **Backend Service Restart**: Port 8002 gracefully restarted following explicit user authorization (clean termination of old process, new PID 410600 launched via virtualenv Python 3.13).

---

## 3. Deployed Source Files
### Backend (Debian Working Copy)
1. `/home/coeai/mindmesh_copy/mindmesh/backend/phase1_text_to_json_ingestion/app/services/email_service.py`
2. `/home/coeai/mindmesh_copy/mindmesh/backend/phase1_text_to_json_ingestion/app/services/password_reset_service.py`
3. `/home/coeai/mindmesh_copy/mindmesh/backend/phase1_text_to_json_ingestion/app/services/auth_service.py`
4. `/home/coeai/mindmesh_copy/mindmesh/backend/phase1_text_to_json_ingestion/app/services/locker_service.py`
5. `/home/coeai/mindmesh_copy/mindmesh/backend/phase1_text_to_json_ingestion/app/database/models/locker.py`
6. `/home/coeai/mindmesh_copy/mindmesh/backend/phase1_text_to_json_ingestion/app/database/models/__init__.py`
7. `/home/coeai/mindmesh_copy/mindmesh/backend/phase1_text_to_json_ingestion/app/database/migrations/006_locker_security_questions.sql`
8. `/home/coeai/mindmesh_copy/mindmesh/backend/phase1_text_to_json_ingestion/app/database/migrations/006_rollback_locker_security_questions.sql`
9. `/home/coeai/mindmesh_copy/mindmesh/backend/phase1_text_to_json_ingestion/app/api/routes/auth.py`
10. `/home/coeai/mindmesh_copy/mindmesh/backend/phase1_text_to_json_ingestion/app/api/routes/locker.py`

### Frontend (Debian Working Copy)
1. `/home/coeai/mindmesh_copy/mindmesh/mindmesh-mobile/src/components/ImageViewerModal.tsx`
2. `/home/coeai/mindmesh_copy/mindmesh/mindmesh-mobile/src/screens/HomeScreen.tsx`
3. `/home/coeai/mindmesh_copy/mindmesh/mindmesh-mobile/src/screens/MemoryDetailScreen.tsx`
4. `/home/coeai/mindmesh_copy/mindmesh/mindmesh-mobile/src/screens/GroupDetailScreen.tsx`
5. `/home/coeai/mindmesh_copy/mindmesh/mindmesh-mobile/src/screens/LockerScreen.tsx`
6. `/home/coeai/mindmesh_copy/mindmesh/mindmesh-mobile/src/local_first/deviceKeyManager.ts`
7. `/home/coeai/mindmesh_copy/mindmesh/mindmesh-mobile/src/services/apiClient.ts`

---

## 4. Live Verification Evidence
| Test Case | Method | Result | Evidence |
|---|---|---|---|
| Port 8002 Startup & Health | `GET /docs` | 200 OK | Process PID 410600 listening on 0.0.0.0:8002 |
| Unregistered Email OTP | `POST /api/v1/auth/forgot-password` | 200 OK | Generic message, 0 DB records created, 0 emails dispatched |
| Registered Email OTP | `POST /api/v1/auth/forgot-password` | 200 OK | Generic message, SHA-256 OTP stored in DB with 5-min expiry |
| Real SMTP Delivery | Gmail App Password via TLS | Delivered | `app.services.email_service: [EMAIL_SERVICE] Password reset OTP delivered successfully via SMTP to p********e@gmail.com` |
| Sender Display Name | RFC 5322 From Header | Verified | `From: MindMesh <parthborle@gmail.com>` |
| Locker Security Questions Setup | `POST /api/v1/locker/security-questions` | 200 OK | 3 questions salted & hashed via PBKDF2 (100k rounds) |
| Security Questions Fetch | `GET /api/v1/locker/security-questions` | 200 OK | Question text returned; answers/salts/hashes strictly excluded |
| Wrong Answers Recovery | `POST /api/v1/locker/recover-with-questions` | 400 Bad Request | Invalid answers rejected, attempt counter incremented |
| Correct Answers Recovery | `POST /api/v1/locker/recover-with-questions` | 200 OK | Password hash updated, active sessions revoked |
| Old Password Invalidation | `POST /api/v1/locker/unlock` | 401 Unauthorized | Pre-recovery password cannot unlock vault |
| New Password Unlock | `POST /api/v1/locker/unlock` | 200 OK | Fresh locker session token issued |
| Normal Password Change | `POST /api/v1/locker/change-password` | 200 OK | Rotated password with current password verified |
| Unlocked State Re-verification | `POST /api/v1/locker/unlock` | 200 OK | Final rotated password verified |

---

## 5. System Invariants & Regression Verification
- **MindSeek Semantic Search**: Untouched and operational.
- **Groups ACL**: Untouched and operational.
- **Normal Ingestion (Text/Image/Audio)**: Preserved and functional.
- **Protected Port 8001**: Untouched (running original service).
- **Protected Database `mindmesh`**: Untouched.
