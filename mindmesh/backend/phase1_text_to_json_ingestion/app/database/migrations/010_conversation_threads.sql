-- ==============================================================================
-- MindMesh Migration: 010_conversation_threads.sql
-- Conversational State, Dialog Turns & Slot Filling Persistence
-- ==============================================================================

-- 1. Table: conversation_threads
CREATE TABLE IF NOT EXISTS conversation_threads (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id VARCHAR(64) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title VARCHAR(256) NOT NULL DEFAULT 'New Conversation',
    state VARCHAR(32) NOT NULL DEFAULT 'ACTIVE', -- ACTIVE, ARCHIVED, DELETED
    current_intent VARCHAR(64),
    slots JSONB NOT NULL DEFAULT '{}'::jsonb,
    clarification_count INT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_conv_threads_user_id ON conversation_threads(user_id);
CREATE INDEX IF NOT EXISTS idx_conv_threads_updated_at ON conversation_threads(updated_at DESC);

-- 2. Table: conversation_turns
CREATE TABLE IF NOT EXISTS conversation_turns (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    thread_id UUID NOT NULL REFERENCES conversation_threads(id) ON DELETE CASCADE,
    role VARCHAR(16) NOT NULL CHECK (role IN ('user', 'assistant', 'system')),
    content TEXT NOT NULL,
    turn_type VARCHAR(32) NOT NULL DEFAULT 'chat', -- chat, clarification, search_result
    rewritten_query TEXT,
    retrieved_memory_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    search_metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_conv_turns_thread_id ON conversation_turns(thread_id);
CREATE INDEX IF NOT EXISTS idx_conv_turns_created_at ON conversation_turns(created_at ASC);
