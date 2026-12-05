DROP TABLE IF EXISTS encrypted_cloud_memories CASCADE;
DROP TABLE IF EXISTS encrypted_cloud_media CASCADE;

CREATE TABLE encrypted_cloud_memories (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id VARCHAR(64) NOT NULL,
    ciphertext_payload TEXT NOT NULL,
    iv VARCHAR(64) NOT NULL,
    auth_tag VARCHAR(64) NOT NULL,
    media_blob_id VARCHAR(64) DEFAULT NULL,
    media_type VARCHAR(32) NOT NULL DEFAULT 'text',
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    is_deleted BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE INDEX idx_cloud_mem_owner ON encrypted_cloud_memories (owner_id);

CREATE TABLE encrypted_cloud_media (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id VARCHAR(64) NOT NULL,
    blob_filename VARCHAR(255) NOT NULL,
    file_size INTEGER NOT NULL,
    content_type VARCHAR(64) NOT NULL DEFAULT 'application/octet-stream',
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_cloud_media_owner ON encrypted_cloud_media (owner_id);
