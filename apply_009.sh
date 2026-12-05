#!/bin/bash
set -e
/home/coeai/mindmesh_copy/mindmesh/postgres/bin/psql -U coeai -d mindmesh_copy -f /home/coeai/mindmesh_copy/mindmesh/backend/phase1_text_to_json_ingestion/app/database/migrations/009_signup_otp_anonymous_and_inbox.sql
/home/coeai/mindmesh_copy/mindmesh/postgres/bin/psql -U coeai -d mindmesh_copy -c INSERT INTO schema_migrations (version, filename, applied_at) VALUES (\x27009\x27, \x27009_signup_otp_anonymous_and_inbox.sql\x27, CURRENT_TIMESTAMP);
