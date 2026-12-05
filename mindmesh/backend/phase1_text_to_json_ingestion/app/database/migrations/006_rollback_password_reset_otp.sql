-- Rollback Migration 005: Drop Password Reset OTP Table

DROP TABLE IF EXISTS password_reset_otps CASCADE;
