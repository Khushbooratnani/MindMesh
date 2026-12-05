-- Rollback Migration 007: User Handles, 30-Day Cooldown & Soft Deletion Lifecycle
-- MindMesh Sovereign Cognitive Architecture

DROP INDEX IF EXISTS idx_phase1_outputs_is_deleted;
ALTER TABLE phase1_outputs DROP COLUMN IF EXISTS deleted_at;
ALTER TABLE phase1_outputs DROP COLUMN IF EXISTS is_deleted;

DROP INDEX IF EXISTS idx_raw_inputs_is_deleted;
ALTER TABLE raw_inputs DROP COLUMN IF EXISTS deleted_at;
ALTER TABLE raw_inputs DROP COLUMN IF EXISTS is_deleted;

DROP INDEX IF EXISTS idx_users_email_lower;
DROP INDEX IF EXISTS idx_users_handle_lower;
ALTER TABLE users DROP COLUMN IF EXISTS username_changed_at;
ALTER TABLE users DROP COLUMN IF EXISTS email;
ALTER TABLE users DROP COLUMN IF EXISTS handle;
