-- Expose each mapping's primary key to the UI so a reviewer can approve/reject it.
CREATE OR REPLACE VIEW v_obligation_impact AS
SELECT
    o.id              AS obligation_id,
    rd.doc_code       AS regulation_doc_code,
    rd.regulator,
    o.clause_ref,
    o.obligation_text,
    o.severity,
    o.owner_function  AS obligation_owner,
    m.target_type,
    m.target_code,
    m.target_doc_code,
    COALESCE(ed.title, c.name, s.name) AS target_name,
    ec.section_ref,
    ec.heading        AS section_heading,
    m.link_type,
    m.relevance_score,
    m.vector_similarity,
    m.current_provision,
    m.rationale,
    m.review_status,
    m.model_used,
    m.created_at,
    m.id              AS mapping_id
FROM obligation_mappings m
JOIN compliance_obligations o ON o.id = m.obligation_id
JOIN regulatory_documents rd  ON rd.id = o.document_id
LEFT JOIN enterprise_chunks ec    ON m.target_type = 'POLICY_SECTION' AND ec.id = m.target_id
LEFT JOIN enterprise_documents ed ON ed.id = ec.document_id
LEFT JOIN controls c ON m.target_type = 'CONTROL' AND c.id = m.target_id
LEFT JOIN systems  s ON m.target_type = 'SYSTEM'  AND s.id = m.target_id;
