-- Migration 006: Private Locker Security Questions Setup & Recovery
-- MindMesh Sovereign Cognitive Architecture

CREATE TABLE IF NOT EXISTS locker_security_questions (
    id VARCHAR(36) PRIMARY KEY,
    locker_id VARCHAR(36) NOT NULL REFERENCES private_lockers(id) ON DELETE CASCADE,
    question_id VARCHAR(64) NOT NULL,
    question_text VARCHAR(256) NOT NULL,
    answer_hash VARCHAR(256) NOT NULL,
    salt VARCHAR(64) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_locker_sec_questions_locker_id ON locker_security_questions(locker_id);
