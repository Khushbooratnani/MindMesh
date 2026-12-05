-- Migration 011: User OAuth Identities for Google and Apple Sign-In
-- MindMesh Sovereign Cognitive Architecture

CREATE TABLE IF NOT EXISTS user_oauth_identities (
    id VARCHAR(36) PRIMARY KEY,
    user_id VARCHAR(64) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    provider VARCHAR(32) NOT NULL, -- 'google' or 'apple'
    provider_user_id VARCHAR(255) NOT NULL, -- stable subject 'sub'
    email VARCHAR(255),
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_provider_uid UNIQUE (provider, provider_user_id)
);

CREATE INDEX IF NOT EXISTS idx_oauth_user_id ON user_oauth_identities (user_id);
CREATE INDEX IF NOT EXISTS idx_oauth_email ON user_oauth_identities (LOWER(email));
CREATE INDEX IF NOT EXISTS idx_oauth_provider_uid ON user_oauth_identities (provider, provider_user_id);
