CREATE TABLE IF NOT EXISTS knowledge_embeddings (
    id SERIAL PRIMARY KEY,
    version_id INTEGER NOT NULL UNIQUE REFERENCES knowledge_versions(id) ON DELETE CASCADE,
    entity_type VARCHAR(100) NOT NULL,
    entity_id INTEGER NOT NULL,
    source_table VARCHAR(100) NOT NULL,
    content TEXT NOT NULL,
    embedding VECTOR(1536) NOT NULL,
    published BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_knowledge_embeddings_published
    ON knowledge_embeddings(published, entity_type, entity_id);
CREATE INDEX IF NOT EXISTS idx_knowledge_embeddings_vector
    ON knowledge_embeddings USING hnsw (embedding vector_cosine_ops);

INSERT INTO knowledge_embeddings (
    version_id, entity_type, entity_id, source_table, content, embedding, published
)
SELECT kv.id, kv.entity_type, kv.entity_id, 'knowledge_versions',
       COALESCE(kv.search_text, kv.content::text), kv.embedding, TRUE
FROM knowledge_versions kv
JOIN review_requests rr ON rr.id = kv.approved_review_id
WHERE kv.version_status = 'PUBLISHED'
  AND rr.review_status IN ('APPROVED', 'PUBLISHED')
  AND kv.embedding IS NOT NULL
ON CONFLICT (version_id) DO NOTHING;
