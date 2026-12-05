-- Migration 005: Password Reset with Email OTP
-- MindMesh Authentication & Password Recovery

CREATE TABLE IF NOT EXISTS password_reset_otps (
    id VARCHAR(36) PRIMARY KEY,
    email VARCHAR(128) NOT NULL,
    otp_hash VARCHAR(256) NOT NULL,
    reset_token_hash VARCHAR(256),
    attempts INTEGER NOT NULL DEFAULT 0,
    verified BOOLEAN NOT NULL DEFAULT FALSE,
    used BOOLEAN NOT NULL DEFAULT FALSE,
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_password_reset_otps_email ON password_reset_otps(email);
CREATE INDEX IF NOT EXISTS idx_password_reset_otps_reset_token_hash ON password_reset_otps(reset_token_hash);
CREATE INDEX IF NOT EXISTS idx_password_reset_otps_expires_at ON password_reset_otps(expires_at);
