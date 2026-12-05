-- Rollback Migration 009
DROP TABLE IF EXISTS signup_verification_otps CASCADE;

ALTER TABLE users DROP COLUMN IF EXISTS is_verified;
ALTER TABLE raw_inputs DROP COLUMN IF EXISTS is_anonymous;
ALTER TABLE raw_inputs DROP COLUMN IF EXISTS anonymous_name;
ALTER TABLE phase1_outputs DROP COLUMN IF EXISTS is_anonymous;
ALTER TABLE phase1_outputs DROP COLUMN IF EXISTS anonymous_name;
ALTER TABLE group_invitations DROP COLUMN IF EXISTS invitee_id;
ALTER TABLE group_invitations DROP COLUMN IF EXISTS is_link_invite;
ALTER TABLE group_invitations DROP COLUMN IF EXISTS max_uses;
ALTER TABLE group_invitations DROP COLUMN IF EXISTS uses_count;
