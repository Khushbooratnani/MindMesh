-- ==============================================================================
-- MindMesh Migration Rollback: 010_rollback_conversation_threads.sql
-- Rollback for conversational state and turns tables
-- ==============================================================================

DROP TABLE IF EXISTS conversation_turns CASCADE;
DROP TABLE IF EXISTS conversation_threads CASCADE;
