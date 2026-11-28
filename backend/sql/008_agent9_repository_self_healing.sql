CREATE TABLE IF NOT EXISTS repository_health_status (
    id SERIAL PRIMARY KEY,
    resource_key VARCHAR(300) NOT NULL UNIQUE,
    resource_type VARCHAR(50) NOT NULL,
    resource_id VARCHAR(150),
    document_id INTEGER REFERENCES regulatory_documents(id) ON DELETE SET NULL,
    issue_type VARCHAR(50) NOT NULL DEFAULT 'NONE',
    recovery_status VARCHAR(50) NOT NULL DEFAULT 'HEALTHY',
    expected_hash VARCHAR(64),
    actual_hash VARCHAR(64),
    details JSONB NOT NULL DEFAULT '{}',
    detected_at TIMESTAMP,
    checked_at TIMESTAMP DEFAULT NOW(),
    recovered_at TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_repository_health_status ON repository_health_status(recovery_status, resource_type);
CREATE INDEX IF NOT EXISTS idx_repository_health_document ON repository_health_status(document_id);

CREATE TABLE IF NOT EXISTS repository_recovery_actions (
    id SERIAL PRIMARY KEY,
    resource_key VARCHAR(300) NOT NULL,
    resource_type VARCHAR(50) NOT NULL,
    resource_id VARCHAR(150),
    document_id INTEGER REFERENCES regulatory_documents(id) ON DELETE SET NULL,
    issue_type VARCHAR(50) NOT NULL,
    recovery_status VARCHAR(50) NOT NULL,
    detected_at TIMESTAMP NOT NULL DEFAULT NOW(),
    recovered_at TIMESTAMP,
    details JSONB NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_repository_recovery_resource
    ON repository_recovery_actions(resource_key, detected_at DESC);
CREATE INDEX IF NOT EXISTS idx_repository_recovery_document
    ON repository_recovery_actions(document_id, detected_at DESC);
