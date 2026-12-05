-- Migration 009: Signup Email OTP, Anonymous Group Memories, Group Invitations Recipient Link & Inbox Integration
-- MindMesh Sovereign Cognitive Architecture

-- 1. Signup verification OTPs table
CREATE TABLE IF NOT EXISTS signup_verification_otps (
    id VARCHAR(36) PRIMARY KEY,
    email VARCHAR(128) NOT NULL,
    username VARCHAR(128) NOT NULL,
    handle VARCHAR(64),
    password_hash VARCHAR(256) NOT NULL,
    otp_hash VARCHAR(256) NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    verified BOOLEAN NOT NULL DEFAULT FALSE,
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    resend_available_at TIMESTAMP WITH TIME ZONE NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_signup_otps_email_lower ON signup_verification_otps (LOWER(email));
CREATE INDEX IF NOT EXISTS idx_signup_otps_username_lower ON signup_verification_otps (LOWER(username));

-- 2. Extend users table with is_verified status (defaults to TRUE so existing accounts are immediately preserved)
ALTER TABLE users ADD COLUMN IF NOT EXISTS is_verified BOOLEAN NOT NULL DEFAULT TRUE;
CREATE INDEX IF NOT EXISTS idx_users_is_verified ON users (is_verified);

-- 3. Extend raw_inputs and phase1_outputs with anonymous group posting metadata
ALTER TABLE raw_inputs ADD COLUMN IF NOT EXISTS is_anonymous BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE raw_inputs ADD COLUMN IF NOT EXISTS anonymous_name VARCHAR(64) DEFAULT NULL;
CREATE INDEX IF NOT EXISTS idx_raw_inputs_is_anonymous ON raw_inputs (is_anonymous);

ALTER TABLE phase1_outputs ADD COLUMN IF NOT EXISTS is_anonymous BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE phase1_outputs ADD COLUMN IF NOT EXISTS anonymous_name VARCHAR(64) DEFAULT NULL;
CREATE INDEX IF NOT EXISTS idx_phase1_outputs_is_anonymous ON phase1_outputs (is_anonymous);

-- 4. Extend group_invitations with immutable recipient user id and link-invite metadata
ALTER TABLE group_invitations ADD COLUMN IF NOT EXISTS invitee_id VARCHAR(64) REFERENCES users(id) ON DELETE CASCADE;
ALTER TABLE group_invitations ADD COLUMN IF NOT EXISTS is_link_invite BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE group_invitations ADD COLUMN IF NOT EXISTS max_uses INTEGER DEFAULT NULL;
ALTER TABLE group_invitations ADD COLUMN IF NOT EXISTS uses_count INTEGER NOT NULL DEFAULT 0;

CREATE INDEX IF NOT EXISTS idx_group_invitations_invitee_id ON group_invitations (invitee_id);
CREATE INDEX IF NOT EXISTS idx_group_invitations_status ON group_invitations (status);
CREATE INDEX IF NOT EXISTS idx_group_invitations_is_link ON group_invitations (is_link_invite);

-- 5. Backfill invitee_id for existing historical invitations where invitee_email matches existing user email or username
UPDATE group_invitations gi
SET invitee_id = u.id
FROM users u
WHERE gi.invitee_id IS NULL
  AND (
    LOWER(gi.invitee_email) = LOWER(u.email)
    OR LOWER(gi.invitee_email) = LOWER(u.username)
    OR LOWER(gi.invitee_email) = LOWER(u.handle)
  );
