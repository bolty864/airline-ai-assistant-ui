-- =====================================================================
-- Agent 6: Compliance Officer Review Agent
-- Run AFTER 001-004. Safe to re-run.
-- =====================================================================

-- ---------- review_requests (spec columns first, additions below) ----------
CREATE TABLE IF NOT EXISTS review_requests (
    id SERIAL PRIMARY KEY,
    entity_type VARCHAR(100) NOT NULL
        CHECK (entity_type IN ('OBLIGATION', 'POLICY_MAPPING', 'GAP_ASSESSMENT', 'IMPACT_ANALYSIS', 'REMEDIATION')),
    entity_id INTEGER NOT NULL,
    submitted_by VARCHAR(100) NOT NULL,
    assigned_reviewer VARCHAR(100),
    review_status VARCHAR(50) NOT NULL DEFAULT 'PENDING'
        CHECK (review_status IN ('PENDING', 'UNDER_REVIEW', 'APPROVED', 'REJECTED', 'REWORK_REQUIRED', 'PUBLISHED')),
    submitted_at TIMESTAMP NOT NULL DEFAULT NOW(),
    reviewed_at TIMESTAMP,
    -- additions
    document_id INTEGER REFERENCES regulatory_documents(id) ON DELETE SET NULL,
    title TEXT,
    priority VARCHAR(20) NOT NULL DEFAULT 'MEDIUM' CHECK (priority IN ('CRITICAL', 'HIGH', 'MEDIUM', 'LOW')),
    due_at TIMESTAMP,
    escalation_level INTEGER NOT NULL DEFAULT 0,
    escalated_to VARCHAR(100),
    escalated_at TIMESTAMP,
    decision_by VARCHAR(100),
    decision_remarks TEXT,
    published_at TIMESTAMP,
    published_by VARCHAR(100),
    snapshot JSONB NOT NULL DEFAULT '{}',          -- exactly what the officer was shown
    snapshot_hash CHAR(64) NOT NULL,               -- approval is refused if the entity no longer matches this
    version INTEGER NOT NULL DEFAULT 1             -- optimistic concurrency / change counter
);
CREATE INDEX IF NOT EXISTS idx_reviews_queue ON review_requests (review_status, priority, due_at);
CREATE INDEX IF NOT EXISTS idx_reviews_document ON review_requests (document_id);
CREATE INDEX IF NOT EXISTS idx_reviews_reviewer ON review_requests (assigned_reviewer, review_status);
-- One open review per artifact; a finished one (REJECTED / PUBLISHED) lets a new review start later.
CREATE UNIQUE INDEX IF NOT EXISTS uq_reviews_open_entity ON review_requests (entity_type, entity_id)
    WHERE review_status IN ('PENDING', 'UNDER_REVIEW', 'REWORK_REQUIRED', 'APPROVED');

-- ---------- review_comments ----------
CREATE TABLE IF NOT EXISTS review_comments (
    id SERIAL PRIMARY KEY,
    review_request_id INTEGER NOT NULL REFERENCES review_requests(id) ON DELETE CASCADE,
    reviewer VARCHAR(100) NOT NULL,
    comment_text TEXT NOT NULL,
    comment_type VARCHAR(50) NOT NULL DEFAULT 'GENERAL',
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_review_comments_review ON review_comments (review_request_id, created_at);

-- ---------- approval_audit_log: append-only, hash-chained per review ----------
CREATE TABLE IF NOT EXISTS approval_audit_log (
    id SERIAL PRIMARY KEY,
    review_request_id INTEGER NOT NULL REFERENCES review_requests(id) ON DELETE RESTRICT,
    action VARCHAR(50) NOT NULL,
    performed_by VARCHAR(100) NOT NULL,
    remarks TEXT,
    created_at TIMESTAMP NOT NULL DEFAULT NOW(),
    -- additions
    from_status VARCHAR(50),
    to_status VARCHAR(50),
    details JSONB NOT NULL DEFAULT '{}',
    prev_hash CHAR(64) NOT NULL,
    entry_hash CHAR(64) NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_approval_audit_review ON approval_audit_log (review_request_id, id);

CREATE OR REPLACE FUNCTION fn_approval_audit_immutable() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'approval_audit_log is append-only (% not allowed)', TG_OP;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_approval_audit_immutable ON approval_audit_log;
CREATE TRIGGER trg_approval_audit_immutable
    BEFORE UPDATE OR DELETE ON approval_audit_log
    FOR EACH ROW EXECUTE FUNCTION fn_approval_audit_immutable();

-- ---------- Lifecycle columns on the five reviewable artifacts ----------
-- DRAFT -> IN_REVIEW -> APPROVED -> ACTIVE ; REJECTED / REWORK_REQUIRED are the other outcomes.
-- Existing rows become DRAFT: nothing is ACTIVE until a Compliance Officer approves it.
ALTER TABLE compliance_obligations
    ADD COLUMN IF NOT EXISTS lifecycle_status VARCHAR(20) NOT NULL DEFAULT 'DRAFT'
        CHECK (lifecycle_status IN ('DRAFT', 'IN_REVIEW', 'APPROVED', 'ACTIVE', 'REJECTED', 'REWORK_REQUIRED')),
    ADD COLUMN IF NOT EXISTS published_at TIMESTAMP,
    ADD COLUMN IF NOT EXISTS published_by VARCHAR(100),
    ADD COLUMN IF NOT EXISTS approved_review_id INTEGER REFERENCES review_requests(id) ON DELETE SET NULL;

ALTER TABLE obligation_mappings
    ADD COLUMN IF NOT EXISTS lifecycle_status VARCHAR(20) NOT NULL DEFAULT 'DRAFT'
        CHECK (lifecycle_status IN ('DRAFT', 'IN_REVIEW', 'APPROVED', 'ACTIVE', 'REJECTED', 'REWORK_REQUIRED')),
    ADD COLUMN IF NOT EXISTS published_at TIMESTAMP,
    ADD COLUMN IF NOT EXISTS published_by VARCHAR(100),
    ADD COLUMN IF NOT EXISTS approved_review_id INTEGER REFERENCES review_requests(id) ON DELETE SET NULL;

ALTER TABLE compliance_gap_assessments
    ADD COLUMN IF NOT EXISTS lifecycle_status VARCHAR(20) NOT NULL DEFAULT 'DRAFT'
        CHECK (lifecycle_status IN ('DRAFT', 'IN_REVIEW', 'APPROVED', 'ACTIVE', 'REJECTED', 'REWORK_REQUIRED')),
    ADD COLUMN IF NOT EXISTS published_at TIMESTAMP,
    ADD COLUMN IF NOT EXISTS published_by VARCHAR(100),
    ADD COLUMN IF NOT EXISTS approved_review_id INTEGER REFERENCES review_requests(id) ON DELETE SET NULL;

ALTER TABLE regulation_change_impacts
    ADD COLUMN IF NOT EXISTS lifecycle_status VARCHAR(20) NOT NULL DEFAULT 'DRAFT'
        CHECK (lifecycle_status IN ('DRAFT', 'IN_REVIEW', 'APPROVED', 'ACTIVE', 'REJECTED', 'REWORK_REQUIRED')),
    ADD COLUMN IF NOT EXISTS published_at TIMESTAMP,
    ADD COLUMN IF NOT EXISTS published_by VARCHAR(100),
    ADD COLUMN IF NOT EXISTS approved_review_id INTEGER REFERENCES review_requests(id) ON DELETE SET NULL;

ALTER TABLE remediation_tasks
    ADD COLUMN IF NOT EXISTS lifecycle_status VARCHAR(20) NOT NULL DEFAULT 'DRAFT'
        CHECK (lifecycle_status IN ('DRAFT', 'IN_REVIEW', 'APPROVED', 'ACTIVE', 'REJECTED', 'REWORK_REQUIRED')),
    ADD COLUMN IF NOT EXISTS published_at TIMESTAMP,
    ADD COLUMN IF NOT EXISTS published_by VARCHAR(100),
    ADD COLUMN IF NOT EXISTS approved_review_id INTEGER REFERENCES review_requests(id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS idx_obligations_lifecycle ON compliance_obligations (lifecycle_status);
CREATE INDEX IF NOT EXISTS idx_gaps_lifecycle ON compliance_gap_assessments (lifecycle_status);
CREATE INDEX IF NOT EXISTS idx_impacts_lifecycle ON regulation_change_impacts (lifecycle_status);

-- ---------- Re-open governance when an approved artifact is silently changed ----------
-- Agents 2-5 upsert in place. If they change the CONTENT of an ACTIVE / APPROVED / REJECTED artifact, it goes
-- back to DRAFT so it cannot stay ACTIVE with text nobody approved. Status-only updates (mapping_status,
-- task status, timestamps ...) are ignored because only the listed content columns are compared.
-- KEEP THE COLUMN LISTS IN SYNC with services/review_entities.py (content_columns).
CREATE OR REPLACE FUNCTION fn_reopen_review_on_content_change() RETURNS trigger AS $$
DECLARE
    col text;
BEGIN
    IF NEW.lifecycle_status IS DISTINCT FROM OLD.lifecycle_status THEN
        RETURN NEW;                                   -- the review workflow itself is changing the status
    END IF;
    IF OLD.lifecycle_status NOT IN ('ACTIVE', 'APPROVED', 'REJECTED') THEN
        RETURN NEW;
    END IF;
    FOREACH col IN ARRAY TG_ARGV LOOP
        IF (to_jsonb(NEW) -> col) IS DISTINCT FROM (to_jsonb(OLD) -> col) THEN
            NEW.lifecycle_status := 'DRAFT';
            NEW.published_at := NULL;
            NEW.published_by := NULL;
            NEW.approved_review_id := NULL;
            RETURN NEW;
        END IF;
    END LOOP;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_reopen_obligations ON compliance_obligations;
CREATE TRIGGER trg_reopen_obligations BEFORE UPDATE ON compliance_obligations
    FOR EACH ROW EXECUTE FUNCTION fn_reopen_review_on_content_change(
        'clause_ref', 'obligation_text', 'obligation_type', 'owner_function', 'severity', 'target_system',
        'citation', 'confidence_score');

DROP TRIGGER IF EXISTS trg_reopen_mappings ON obligation_mappings;
CREATE TRIGGER trg_reopen_mappings BEFORE UPDATE ON obligation_mappings
    FOR EACH ROW EXECUTE FUNCTION fn_reopen_review_on_content_change(
        'obligation_id', 'target_type', 'target_id', 'target_code', 'target_doc_code', 'link_type',
        'relevance_score', 'current_provision', 'rationale');

DROP TRIGGER IF EXISTS trg_reopen_gaps ON compliance_gap_assessments;
CREATE TRIGGER trg_reopen_gaps BEFORE UPDATE ON compliance_gap_assessments
    FOR EACH ROW EXECUTE FUNCTION fn_reopen_review_on_content_change(
        'obligation_id', 'mapping_id', 'gap_type', 'risk_rating', 'coverage_score', 'observation',
        'recommendation', 'confidence_score', 'owner_function', 'additional_gaps', 'needs_review');

DROP TRIGGER IF EXISTS trg_reopen_impacts ON regulation_change_impacts;
CREATE TRIGGER trg_reopen_impacts BEFORE UPDATE ON regulation_change_impacts
    FOR EACH ROW EXECUTE FUNCTION fn_reopen_review_on_content_change(
        'clause_ref', 'change_type', 'old_clause', 'new_clause', 'risk_rating', 'summary', 'remediation_action',
        'affected_controls', 'affected_systems', 'affected_teams', 'confidence_score', 'new_obligation_id');

DROP TRIGGER IF EXISTS trg_reopen_tasks ON remediation_tasks;
CREATE TRIGGER trg_reopen_tasks BEFORE UPDATE ON remediation_tasks
    FOR EACH ROW EXECUTE FUNCTION fn_reopen_review_on_content_change(
        'impact_id', 'task_name', 'owner_team', 'priority', 'due_days', 'detail');
