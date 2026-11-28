CREATE TABLE IF NOT EXISTS data_discovery_scans (
    id SERIAL PRIMARY KEY,
    status VARCHAR(30) NOT NULL DEFAULT 'RUNNING',
    sources JSONB NOT NULL DEFAULT '[]',
    summary JSONB NOT NULL DEFAULT '{}',
    started_at TIMESTAMP NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS data_discovery_findings (
    id SERIAL PRIMARY KEY,
    scan_id INTEGER NOT NULL REFERENCES data_discovery_scans(id) ON DELETE CASCADE,
    source_type VARCHAR(30) NOT NULL,
    source VARCHAR(500) NOT NULL,
    location VARCHAR(1000) NOT NULL,
    column_name VARCHAR(300) NOT NULL,
    data_type VARCHAR(80) NOT NULL,
    classification VARCHAR(50) NOT NULL,
    risk VARCHAR(20) NOT NULL,
    risk_score INTEGER NOT NULL,
    match_count INTEGER NOT NULL,
    confidence DOUBLE PRECISION NOT NULL,
    details JSONB NOT NULL DEFAULT '{}',
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_data_discovery_findings_scan ON data_discovery_findings(scan_id);
CREATE INDEX IF NOT EXISTS idx_data_discovery_findings_risk ON data_discovery_findings(risk, classification);

CREATE TABLE IF NOT EXISTS sensitive_data_inventory (
    id SERIAL PRIMARY KEY,
    source_type VARCHAR(30) NOT NULL,
    source VARCHAR(500) NOT NULL,
    location VARCHAR(1000) NOT NULL,
    column_name VARCHAR(300) NOT NULL,
    data_type VARCHAR(80) NOT NULL,
    classification VARCHAR(50) NOT NULL,
    risk VARCHAR(20) NOT NULL,
    risk_score INTEGER NOT NULL,
    match_count INTEGER NOT NULL,
    confidence DOUBLE PRECISION NOT NULL,
    last_scan_id INTEGER REFERENCES data_discovery_scans(id) ON DELETE SET NULL,
    first_seen_at TIMESTAMP NOT NULL DEFAULT NOW(),
    last_seen_at TIMESTAMP NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_sensitive_data_inventory_field UNIQUE (source_type, location, column_name, data_type)
);
CREATE INDEX IF NOT EXISTS idx_sensitive_data_inventory_risk ON sensitive_data_inventory(risk, classification);
