-- Agent 5 policy drafts are stored as Agent 7 knowledge versions and reviewed by Agent 6.
-- Run after sql/009_agent10_data_discovery.sql. Safe to re-run.

ALTER TABLE knowledge_versions
    ADD COLUMN IF NOT EXISTS lifecycle_status VARCHAR(20) NOT NULL DEFAULT 'DRAFT'
        CHECK (lifecycle_status IN ('DRAFT', 'IN_REVIEW', 'APPROVED', 'ACTIVE', 'REJECTED', 'REWORK_REQUIRED'));

ALTER TABLE review_requests DROP CONSTRAINT IF EXISTS review_requests_entity_type_check;
ALTER TABLE review_requests
    ADD CONSTRAINT review_requests_entity_type_check
        CHECK (entity_type IN (
            'OBLIGATION', 'POLICY_MAPPING', 'GAP_ASSESSMENT', 'IMPACT_ANALYSIS', 'REMEDIATION', 'KNOWLEDGE_VERSION'
        ));

CREATE INDEX IF NOT EXISTS idx_knowledge_source_document
    ON knowledge_versions (((content->>'source_document_id')))
    WHERE entity_type = 'POLICY';

DROP TRIGGER IF EXISTS trg_reopen_knowledge_version ON knowledge_versions;
CREATE TRIGGER trg_reopen_knowledge_version BEFORE UPDATE ON knowledge_versions
    FOR EACH ROW EXECUTE FUNCTION fn_reopen_review_on_content_change(
        'version_number', 'effective_date', 'expiry_date', 'content', 'search_text');
