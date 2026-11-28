CREATE TABLE IF NOT EXISTS knowledge_versions (
    id SERIAL PRIMARY KEY,
    entity_type VARCHAR(100) NOT NULL,
    entity_id INTEGER NOT NULL,
    version_number VARCHAR(50) NOT NULL,
    version_status VARCHAR(50) NOT NULL DEFAULT 'DRAFT',
    effective_date DATE,
    expiry_date DATE,
    previous_version_id INTEGER REFERENCES knowledge_versions(id) ON DELETE SET NULL,
    published_by VARCHAR(100),
    published_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT NOW(),
    approved_review_id INTEGER,
    content JSONB NOT NULL DEFAULT '{}',
    search_text TEXT,
    embedding vector(1536),
    CONSTRAINT uq_knowledge_entity_version UNIQUE (entity_type, entity_id, version_number),
    CONSTRAINT ck_knowledge_status CHECK (version_status IN ('DRAFT','REVIEW','APPROVED','PUBLISHED','SUPERSEDED','ARCHIVED'))
);
CREATE INDEX IF NOT EXISTS idx_knowledge_entity ON knowledge_versions(entity_type, entity_id);
CREATE INDEX IF NOT EXISTS idx_knowledge_status ON knowledge_versions(version_status);
CREATE INDEX IF NOT EXISTS idx_knowledge_effective ON knowledge_versions(effective_date);
CREATE INDEX IF NOT EXISTS idx_knowledge_embedding ON knowledge_versions USING hnsw (embedding vector_cosine_ops);

CREATE TABLE IF NOT EXISTS publication_history (
    id SERIAL PRIMARY KEY,
    entity_type VARCHAR(100) NOT NULL,
    entity_id INTEGER NOT NULL,
    version_id INTEGER NOT NULL REFERENCES knowledge_versions(id) ON DELETE CASCADE,
    action_type VARCHAR(50) NOT NULL,
    action_by VARCHAR(100) NOT NULL,
    remarks TEXT,
    created_at TIMESTAMP DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_publication_history ON publication_history(entity_type, entity_id, created_at);

CREATE TABLE IF NOT EXISTS knowledge_archive (
    id SERIAL PRIMARY KEY,
    entity_type VARCHAR(100) NOT NULL,
    entity_id INTEGER NOT NULL,
    archived_version_id INTEGER NOT NULL REFERENCES knowledge_versions(id) ON DELETE CASCADE,
    archive_reason TEXT,
    archived_at TIMESTAMP DEFAULT NOW()
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_knowledge_archive_version ON knowledge_archive(archived_version_id);
