-- Migration 007: User Handles, 30-Day Cooldown & Soft Deletion Lifecycle
-- MindMesh Sovereign Cognitive Architecture

-- 1. Extend users table with unique handle, email and change cooldown tracking
ALTER TABLE users ADD COLUMN IF NOT EXISTS handle VARCHAR(64);
ALTER TABLE users ADD COLUMN IF NOT EXISTS email VARCHAR(128);
ALTER TABLE users ADD COLUMN IF NOT EXISTS username_changed_at TIMESTAMP WITH TIME ZONE DEFAULT NULL;

-- Create case-insensitive unique index for handles
CREATE UNIQUE INDEX IF NOT EXISTS idx_users_handle_lower ON users (LOWER(handle));

-- Create index for email lookup
CREATE INDEX IF NOT EXISTS idx_users_email_lower ON users (LOWER(email));

-- Backfill email from username where username contains '@'
UPDATE users SET email = LOWER(username) WHERE email IS NULL AND username LIKE '%@%';

-- 2. Extend raw_inputs table with soft-deletion fields
ALTER TABLE raw_inputs ADD COLUMN IF NOT EXISTS is_deleted BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE raw_inputs ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMP WITH TIME ZONE DEFAULT NULL;
CREATE INDEX IF NOT EXISTS idx_raw_inputs_is_deleted ON raw_inputs (is_deleted);

-- 3. Extend phase1_outputs table with soft-deletion fields
ALTER TABLE phase1_outputs ADD COLUMN IF NOT EXISTS is_deleted BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE phase1_outputs ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMP WITH TIME ZONE DEFAULT NULL;
CREATE INDEX IF NOT EXISTS idx_phase1_outputs_is_deleted ON phase1_outputs (is_deleted);
