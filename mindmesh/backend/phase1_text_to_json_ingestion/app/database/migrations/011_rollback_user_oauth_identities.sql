-- Rollback Migration 011: Drop user_oauth_identities
DROP TABLE IF EXISTS user_oauth_identities CASCADE;
