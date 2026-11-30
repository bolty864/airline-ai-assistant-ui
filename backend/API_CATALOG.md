# API Catalog

Generated from the FastAPI OpenAPI schema for **AeroComply AI 1.0.0**.

Base URL: `http://localhost:8000`  
Swagger UI: [http://localhost:8000/docs](http://localhost:8000/docs)  
JSON catalog: [`API_CATALOG.json`](./API_CATALOG.json).

`*` marks a required input. Response schemas and all request/response model definitions are included in the JSON file.

## Agent 1 - Regulatory Monitoring

### `GET /api/health` - Health Check
- **Path/query/header parameters:** none
- **Request body:** none
- **Responses:** 200 application/json HealthResponse (status*: string; database_connected*: boolean; blob_storage_connected*: boolean; storage_mode*: string; watchdog_active*: boolean; watchdog_interval_seconds*: integer; llm_configured*: boolean; embedding_configured*: boolean; llm_deployment*: string; embedding_deployment*: string; timestamp*: date-time). Deployment presence is reported; Azure availability is not probed.

### `GET /api/documents` - List Documents
- **Path/query/header parameters:** query `regulator` (string | null, optional); query `status` (string | null, optional)
- **Request body:** none
- **Responses:** 200 application/json DocumentList (total*: integer; documents*: array[DocumentOut]); 422 application/json HTTPValidationError (detail: array[ValidationError])

### `GET /api/documents/{doc_code}/obligations` - Get Document Obligations
- **Path/query/header parameters:** path `doc_code` (string, required)
- **Request body:** none
- **Responses:** 200 application/json DocumentObligations (doc_code*: string; status*: string | null; obligations_count*: integer; obligations*: array[ObligationOut]); 422 application/json HTTPValidationError (detail: array[ValidationError])

### `GET /api/audit-logs` - Get Audit Logs
- **Path/query/header parameters:** query `limit` (integer, optional, default=20); query `doc_code` (string | null, optional)
- **Request body:** none
- **Responses:** 200 application/json AuditLogList (logs*: array[AuditLogOut]); 422 application/json HTTPValidationError (detail: array[ValidationError])

### `POST /api/ingest` - Ingest Document
- **Path/query/header parameters:** none
- **Request body:** required application/json IngestRequest (doc_code*: string; filename*: string; regulator*: string; title*: string; source_url*: string; wait: boolean)
- **Responses:** 200 application/json IngestResponse (document_id*: integer; doc_code*: string; event*: string; changed*: boolean; sha256_hash*: string; version_tag*: string | null; blob_path*: string; format*: string; message*: string; extraction: ExtractionSummary | null; extraction_scheduled: boolean); 422 application/json HTTPValidationError (detail: array[ValidationError])

### `POST /api/demo/upload-regulation` - Upload Regulatory File
- **Path/query/header parameters:** none
- **Request body:** required multipart/form-data with `file` (PDF, DOCX, or HTML; limited by `SOURCE_MAX_BYTES`), `regulator`, and optional `title`
- **Responses:** 201 application/json IngestResponse; 404 when demo endpoints are disabled; 413 when the file exceeds the configured limit; 415 for unsupported file types; 422 for invalid form data
- Stores the file through Agent 1. The Demo Mode UI then runs Agents 2–4 sequentially; manual uploads do not have a regulator URL for watchdog restoration.

### `POST /api/crawl/trigger` - Trigger Crawl
- **Path/query/header parameters:** none
- **Request body:** required application/json CrawlTriggerRequest (regulators: array[string]; max_items: integer)
- **Responses:** 200 application/json CrawlResponse (message*: string; targets*: array[string]; not_supported: array[string]; total_processed*: integer; ingested_documents*: object); 422 application/json HTTPValidationError (detail: array[ValidationError])
- Automated public crawlers currently exist only for DGCA and CERT-In; other requested regulators are reported as unsupported.

### `POST /api/watchdog/scan` - Force Watchdog Scan
- **Path/query/header parameters:** none
- **Request body:** none
- **Responses:** 200 application/json ScanResult (scanned*: integer; healthy*: integer; healed*: integer; failed*: integer; actions: array[HealAction]; scan_duration_ms: integer; skipped: boolean)

### `POST /api/demo/simulate-delete` - Simulate Blob Deletion
- **Path/query/header parameters:** none
- **Request body:** required application/json SimulateDeleteRequest (doc_code*: string)
- **Responses:** 200 application/json schema not declared in OpenAPI; 422 application/json HTTPValidationError (detail: array[ValidationError])
- **Runtime payload (response schema not declared):** Object: message, doc_code, deleted_blob, existed, note.
- The demo deletes only the blob; the registered document remains so the watchdog can restore it.

## Agent 2 - Obligation Extraction

### `POST /api/obligations/extract/{document_id}` - Extract Obligations
- **Path/query/header parameters:** path `document_id` (integer, required); query `force` (boolean, optional, default=False); query `run_in_background` (boolean, optional, default=False)
- **Request body:** none
- **Responses:** 200 application/json ExtractionSummary | ExtractionAccepted; 202 application/json ExtractionAccepted (document_id*: integer; status: string; message*: string); 404: no response body; 409: no response body; 422: no response body; 502: no response body

### `GET /api/obligations/document/{document_id}` - List Obligations
- **Path/query/header parameters:** path `document_id` (integer, required)
- **Request body:** none
- **Responses:** 200 application/json array[ObligationOut]; 422 application/json HTTPValidationError (detail: array[ValidationError])

## Agent 3 - Policy & Control Mapping

### `POST /api/mapping/ingest` - Ingest Enterprise Repository
- **Path/query/header parameters:** none
- **Request body:** none
- **Responses:** 200 application/json schema not declared in OpenAPI
- **Runtime payload (response schema not declared):** Object: indexed[], unchanged[], archived[], failed[{path,error}], chunks, systems, controls, obligations_requeued, embedding_tokens.

### `POST /api/mapping/map/pending` - Map Pending
- **Path/query/header parameters:** query `limit` (integer | null, optional)
- **Request body:** none
- **Responses:** 200 application/json schema not declared in OpenAPI; 422 application/json HTTPValidationError (detail: array[ValidationError])
- **Runtime payload (response schema not declared):** Object: processed; when work is found, also by_document, llm_usage, embedding_tokens, results[].

### `POST /api/mapping/map/document/{doc_code}` - Map Document
- **Path/query/header parameters:** path `doc_code` (string, required)
- **Request body:** none
- **Responses:** 200 application/json schema not declared in OpenAPI; 422 application/json HTTPValidationError (detail: array[ValidationError])
- **Runtime payload (response schema not declared):** Object: processed; when work is found, also by_document, llm_usage, embedding_tokens, results[].

### `POST /api/mapping/map/obligations` - Map Obligations
- **Path/query/header parameters:** none
- **Request body:** required application/json ObligationIds (obligation_ids*: array[integer])
- **Responses:** 200 application/json schema not declared in OpenAPI; 422 application/json HTTPValidationError (detail: array[ValidationError])
- **Runtime payload (response schema not declared):** Object: processed; when work is found, also by_document, llm_usage, embedding_tokens, results[].

### `GET /api/mapping/impact/{doc_code}` - Impact
- **Path/query/header parameters:** path `doc_code` (string, required)
- **Request body:** none
- **Responses:** 200 application/json schema not declared in OpenAPI; 422 application/json HTTPValidationError (detail: array[ValidationError])
- **Runtime payload (response schema not declared):** Array of obligations with obligation_id, clause, obligation, severity, mapping_status, policies[], controls[], and systems[].

### `PATCH /api/mapping/mappings/{mapping_id}` - Review Mapping
- **Path/query/header parameters:** path `mapping_id` (integer, required)
- **Request body:** required application/json ReviewUpdate (review_status*: enum(PROPOSED, CONFIRMED, REJECTED))
- **Responses:** 200 application/json schema not declared in OpenAPI; 422 application/json HTTPValidationError (detail: array[ValidationError])
- **Runtime payload (response schema not declared):** Object: id, review_status.

## Agent 4 - Gap Assessment

### `POST /api/gaps/analyze/{document_id}` - Analyze Gaps
- **Path/query/header parameters:** path `document_id` (integer, required); query `force` (boolean, optional, default=False); query `run_in_background` (boolean, optional, default=False)
- **Request body:** none
- **Responses:** 200 application/json GapAnalysisSummary | GapAnalysisAccepted; 202 application/json GapAnalysisAccepted (document_id*: integer; status: string; message*: string); 404: no response body; 409: no response body; 502: no response body; 422 application/json HTTPValidationError (detail: array[ValidationError])

### `GET /api/gaps/{document_id}` - Get Gaps
- **Path/query/header parameters:** path `document_id` (integer, required); query `risk_rating` (string | null, optional); query `gap_type` (string | null, optional)
- **Request body:** none
- **Responses:** 200 application/json GapReport (document_id*: integer; doc_code*: string; stats*: GapStats; assessments*: array[GapAssessmentOut]); 404: no response body; 422 application/json HTTPValidationError (detail: array[ValidationError])

## Agent 5 - Policy Drafting

### `POST /api/policy-drafts/{document_id}` - Generate Policy Draft
- **Path/query/header parameters:** path `document_id` (integer, required)
- **Request body:** required application/json PolicyDraftRequest (obligation_id*: integer; policy_doc_code: string | null; new_policy_section: boolean, default false; effective_date*: date; expiry_date: date | null)
- **Responses:** 201 application/json PolicyDraftOut (version_id*: integer; version*: string; version_status*: string; policy_doc_code*: string; policy_title*: string; source_document_id*: integer; obligation_id*: integer; clause_ref: string | null; effective_date*: date; content*: object; sources*: array[object]; next_steps*: array[string]); 404/409/422/502 errors
- Requires a non-compliant Agent 4 gap. By default, an active mapped policy section is required; set `new_policy_section=true` with an active `policy_doc_code` to propose a new section from the regulation and gap without asserting a mapping. The response is a draft knowledge version requiring Agent 6 approval and Agent 7 publication.

## Supplemental - Impact Analysis

### `POST /api/impact-analysis/{document_id}` - Analyze Impact
- **Path/query/header parameters:** path `document_id` (integer, required); query `force` (boolean, optional, default=False); query `run_in_background` (boolean, optional, default=False); query `compare_to_document_id` (integer | null, optional)
- **Request body:** none
- **Responses:** 200 application/json ImpactAnalysisSummary | ImpactAccepted; 202 application/json ImpactAccepted (document_id*: integer; status: string; message*: string); 404: no response body; 409: no response body; 422: no response body; 502: no response body

### `GET /api/impact-analysis/{document_id}` - Get Impact Analysis
- **Path/query/header parameters:** path `document_id` (integer, required); query `risk_rating` (string | null, optional); query `change_type` (string | null, optional)
- **Request body:** none
- **Responses:** 200 application/json ImpactReport (document_id*: integer; doc_code*: string; regulator: string | null; status: string; baseline: string | null; previous_version: string | null; current_version: string | null; overall_risk_rating: string | null; overall_risk_score: number | null; summary: string | null; pending_mapping: array[integer]; analyzed_at: date-time | null; stats: ImpactStats; impacts: array[ChangeImpactOut]); 404: no response body; 422 application/json HTTPValidationError (detail: array[ValidationError])

### `GET /api/remediation-tasks/{document_id}` - Get Remediation Tasks
- **Path/query/header parameters:** path `document_id` (integer, required); query `status` (string | null, optional); query `priority` (string | null, optional); query `owner_team` (string | null, optional)
- **Request body:** none
- **Responses:** 200 application/json TaskReport (document_id*: integer; doc_code*: string; total: integer; by_status: object; by_priority: object; by_team: object; tasks: array[RemediationTaskOut]); 404: no response body; 422 application/json HTTPValidationError (detail: array[ValidationError])

## Agent 6 - Human Review

### `POST /api/reviews/create` - Create Review
- **Path/query/header parameters:** header `X-Actor` (string | null, optional); header `X-Actor-Role` (string | null, optional)
- **Request body:** required application/json ReviewCreateRequest (entity_type*: EntityType; entity_id*: integer; assigned_reviewer: string | null; priority: Priority | null; due_at: date-time | null; notes: string | null; submitted_by: string | null)
- **Responses:** 201 application/json ReviewOut (id*: integer; entity_type*: string; entity_id*: integer; document_id: integer | null; title: string | null; priority*: string; submitted_by*: string; assigned_reviewer: string | null; review_status*: string; submitted_at*: date-time; reviewed_at: date-time | null; due_at: date-time | null; escalation_level: integer; escalated_to: string | null; decision_by: string | null; decision_remarks: string | null; published_at: date-time | null; published_by: string | null; version: integer; review_type*: ReviewType; overdue*: boolean); 401: no response body; 403: no response body; 404: no response body; 409: no response body; 422: no response body

### `POST /api/reviews/create-bulk` - Create Reviews For Document
- **Path/query/header parameters:** header `X-Actor` (string | null, optional); header `X-Actor-Role` (string | null, optional)
- **Request body:** required application/json BulkCreateRequest (document_id*: integer; entity_types: array[EntityType] | null; submitted_by: string | null)
- **Responses:** 200 application/json BulkCreateOut (document_id*: integer; created_count*: integer; skipped_count*: integer; created*: array[ReviewOut]; skipped*: array[BulkCreateSkipped]); 401: no response body; 403: no response body; 404: no response body; 409: no response body; 422: no response body

### `GET /api/reviews/pending` - Pending Reviews
- **Path/query/header parameters:** query `reviewer` (string | null, optional); query `entity_type` (EntityType | null, optional); query `priority` (Priority | null, optional); query `document_id` (integer | null, optional); query `overdue_only` (boolean, optional, default=False); query `include_rework` (boolean, optional, default=False); query `limit` (integer, optional, default=50); query `offset` (integer, optional, default=0)
- **Request body:** none
- **Responses:** 200 application/json ReviewList (total*: integer; limit*: integer; offset*: integer; items*: array[ReviewOut]); 422 application/json HTTPValidationError (detail: array[ValidationError])

### `GET /api/reviews/stats` - Review Stats
- **Path/query/header parameters:** none
- **Request body:** none
- **Responses:** 200 application/json ReviewStatsOut (by_status*: object; pending_total*: integer; pending_by_entity_type*: object; pending_by_priority*: object; overdue*: integer; escalated*: integer; published_total*: integer)

### `GET /api/reviews` - List Reviews
- **Path/query/header parameters:** query `review_status` (ReviewStatus | null, optional); query `reviewer` (string | null, optional); query `entity_type` (EntityType | null, optional); query `priority` (Priority | null, optional); query `document_id` (integer | null, optional); query `limit` (integer, optional, default=50); query `offset` (integer, optional, default=0)
- **Request body:** none
- **Responses:** 200 application/json ReviewList (total*: integer; limit*: integer; offset*: integer; items*: array[ReviewOut]); 422 application/json HTTPValidationError (detail: array[ValidationError])

### `POST /api/reviews/sla-check` - Run Sla Check
- **Path/query/header parameters:** header `X-Actor` (string | null, optional); header `X-Actor-Role` (string | null, optional)
- **Request body:** none
- **Responses:** 200 application/json SlaSweepOut (escalated_count*: integer; review_ids*: array[integer]); 401: no response body; 403: no response body; 404: no response body; 409: no response body; 422: no response body

### `POST /api/reviews/start/{review_id}` - Start Review
- **Path/query/header parameters:** path `review_id` (integer, required); header `X-Actor` (string | null, optional); header `X-Actor-Role` (string | null, optional)
- **Request body:** none
- **Responses:** 200 application/json ReviewOut (id*: integer; entity_type*: string; entity_id*: integer; document_id: integer | null; title: string | null; priority*: string; submitted_by*: string; assigned_reviewer: string | null; review_status*: string; submitted_at*: date-time; reviewed_at: date-time | null; due_at: date-time | null; escalation_level: integer; escalated_to: string | null; decision_by: string | null; decision_remarks: string | null; published_at: date-time | null; published_by: string | null; version: integer; review_type*: ReviewType; overdue*: boolean); 401: no response body; 403: no response body; 404: no response body; 409: no response body; 422: no response body

### `POST /api/reviews/approve/{review_id}` - Approve Review
- **Path/query/header parameters:** path `review_id` (integer, required); header `X-Actor` (string | null, optional); header `X-Actor-Role` (string | null, optional)
- **Request body:** optional application/json ApproveRequest | null
- **Responses:** 200 application/json ReviewDecisionOut (review_id*: integer; entity_type*: string; entity_id*: integer; review_status*: string; reviewer: string | null; comments: string | null; published*: boolean; published_at: date-time | null; artifact_status*: string); 401: no response body; 403: no response body; 404: no response body; 409: no response body; 422: no response body

### `POST /api/reviews/reject/{review_id}` - Reject Review
- **Path/query/header parameters:** path `review_id` (integer, required); header `X-Actor` (string | null, optional); header `X-Actor-Role` (string | null, optional)
- **Request body:** required application/json RejectRequest (remarks*: string)
- **Responses:** 200 application/json ReviewDecisionOut (review_id*: integer; entity_type*: string; entity_id*: integer; review_status*: string; reviewer: string | null; comments: string | null; published*: boolean; published_at: date-time | null; artifact_status*: string); 401: no response body; 403: no response body; 404: no response body; 409: no response body; 422: no response body

### `POST /api/reviews/request-changes/{review_id}` - Request Changes
- **Path/query/header parameters:** path `review_id` (integer, required); header `X-Actor` (string | null, optional); header `X-Actor-Role` (string | null, optional)
- **Request body:** required application/json RequestChangesRequest (remarks*: string)
- **Responses:** 200 application/json ReviewDecisionOut (review_id*: integer; entity_type*: string; entity_id*: integer; review_status*: string; reviewer: string | null; comments: string | null; published*: boolean; published_at: date-time | null; artifact_status*: string); 401: no response body; 403: no response body; 404: no response body; 409: no response body; 422: no response body

### `POST /api/reviews/resubmit/{review_id}` - Resubmit Review
- **Path/query/header parameters:** path `review_id` (integer, required); header `X-Actor` (string | null, optional); header `X-Actor-Role` (string | null, optional)
- **Request body:** optional application/json ResubmitRequest | null
- **Responses:** 200 application/json ReviewOut (id*: integer; entity_type*: string; entity_id*: integer; document_id: integer | null; title: string | null; priority*: string; submitted_by*: string; assigned_reviewer: string | null; review_status*: string; submitted_at*: date-time; reviewed_at: date-time | null; due_at: date-time | null; escalation_level: integer; escalated_to: string | null; decision_by: string | null; decision_remarks: string | null; published_at: date-time | null; published_by: string | null; version: integer; review_type*: ReviewType; overdue*: boolean); 401: no response body; 403: no response body; 404: no response body; 409: no response body; 422: no response body

### `POST /api/reviews/publish/{review_id}` - Publish Review
- **Path/query/header parameters:** path `review_id` (integer, required); header `X-Actor` (string | null, optional); header `X-Actor-Role` (string | null, optional)
- **Request body:** none
- **Responses:** 200 application/json ReviewDecisionOut (review_id*: integer; entity_type*: string; entity_id*: integer; review_status*: string; reviewer: string | null; comments: string | null; published*: boolean; published_at: date-time | null; artifact_status*: string); 401: no response body; 403: no response body; 404: no response body; 409: no response body; 422: no response body

### `POST /api/reviews/assign/{review_id}` - Assign Review
- **Path/query/header parameters:** path `review_id` (integer, required); header `X-Actor` (string | null, optional); header `X-Actor-Role` (string | null, optional)
- **Request body:** required application/json AssignRequest (reviewer*: string)
- **Responses:** 200 application/json ReviewOut (id*: integer; entity_type*: string; entity_id*: integer; document_id: integer | null; title: string | null; priority*: string; submitted_by*: string; assigned_reviewer: string | null; review_status*: string; submitted_at*: date-time; reviewed_at: date-time | null; due_at: date-time | null; escalation_level: integer; escalated_to: string | null; decision_by: string | null; decision_remarks: string | null; published_at: date-time | null; published_by: string | null; version: integer; review_type*: ReviewType; overdue*: boolean); 401: no response body; 403: no response body; 404: no response body; 409: no response body; 422: no response body

### `POST /api/reviews/escalate/{review_id}` - Escalate Review
- **Path/query/header parameters:** path `review_id` (integer, required); header `X-Actor` (string | null, optional); header `X-Actor-Role` (string | null, optional)
- **Request body:** required application/json EscalateRequest (reason*: string; escalate_to: string | null)
- **Responses:** 200 application/json ReviewOut (id*: integer; entity_type*: string; entity_id*: integer; document_id: integer | null; title: string | null; priority*: string; submitted_by*: string; assigned_reviewer: string | null; review_status*: string; submitted_at*: date-time; reviewed_at: date-time | null; due_at: date-time | null; escalation_level: integer; escalated_to: string | null; decision_by: string | null; decision_remarks: string | null; published_at: date-time | null; published_by: string | null; version: integer; review_type*: ReviewType; overdue*: boolean); 401: no response body; 403: no response body; 404: no response body; 409: no response body; 422: no response body

### `POST /api/reviews/comment/{review_id}` - Add Comment
- **Path/query/header parameters:** path `review_id` (integer, required); header `X-Actor` (string | null, optional); header `X-Actor-Role` (string | null, optional)
- **Request body:** required application/json CommentCreateRequest (text*: string; comment_type: CommentType)
- **Responses:** 201 application/json CommentOut (id*: integer; review_request_id*: integer; reviewer*: string; comment_text*: string; comment_type*: string; created_at*: date-time); 401: no response body; 403: no response body; 404: no response body; 409: no response body; 422: no response body

### `GET /api/reviews/{review_id}` - Get Review
- **Path/query/header parameters:** path `review_id` (integer, required)
- **Request body:** none
- **Responses:** 200 application/json ReviewDetailOut (review*: ReviewOut; snapshot*: object; stale: boolean; comments: array[CommentOut]; audit_trail: array[AuditEntryOut]; audit_chain_valid: boolean; audit_chain_broken_at: integer | null); 404: no response body; 422 application/json HTTPValidationError (detail: array[ValidationError])

### `GET /api/reviews/{review_id}/audit` - Get Audit Trail
- **Path/query/header parameters:** path `review_id` (integer, required)
- **Request body:** none
- **Responses:** 200 application/json array[AuditEntryOut]; 404: no response body; 422 application/json HTTPValidationError (detail: array[ValidationError])

### `GET /api/reviews/{review_id}/audit/verify` - Verify Audit Trail
- **Path/query/header parameters:** path `review_id` (integer, required)
- **Request body:** none
- **Responses:** 200 application/json AuditVerifyOut (review_id*: integer; chain_valid*: boolean; entries_checked*: integer; first_broken_entry_id: integer | null); 404: no response body; 422 application/json HTTPValidationError (detail: array[ValidationError])

## Agent 7 - Knowledge Governance

### `GET /api/governance/knowledge-base/document` - Get Company Knowledge-Base Document
- **Path/query/header parameters:** none
- **Request body:** none
- **Responses:** 200 application/json KnowledgeBaseDocumentOut (filename*: string; container*: string; sha256*: string; content*: string); 404/503: error response

### `GET /api/governance/knowledge-base/document/download` - Download Company Knowledge-Base DOCX
- **Path/query/header parameters:** none
- **Request body:** none
- **Responses:** 200 application/vnd.openxmlformats-officedocument.wordprocessingml.document; 404/503: error response

### `GET /api/governance/knowledge-base/drafts/{version_id}/download` - Download Staged Knowledge-Base Draft
- **Path/query/header parameters:** path `version_id` (integer, required)
- **Request body:** none
- **Responses:** 200 application/vnd.openxmlformats-officedocument.wordprocessingml.document; 404/503: error response

### `POST /api/governance/version` - Create Governance Version
- **Path/query/header parameters:** none
- **Request body:** required application/json VersionCreateRequest (entity_type*: string; entity_id*: integer; version*: string; status: string; effective_date: date | null; expiry_date: date | null; previous_version_id: integer | null; approved_review_id: integer | null; content: object; search_text: string | null)
- **Responses:** 201 application/json GovernanceVersionOut (id*: integer; entity_type*: string; entity_id*: integer; version_number*: string; version_status*: string; effective_date*: date | null; expiry_date*: date | null; previous_version_id*: integer | null; published_by*: string | null; published_at*: date-time | null; created_at*: date-time | null); 422 application/json HTTPValidationError (detail: array[ValidationError])

### `POST /api/governance/publish` - Publish Governance Version
- **Path/query/header parameters:** none
- **Request body:** required application/json PublishRequest (version_id*: integer; published_by*: string; remarks: string | null)
- **Responses:** 200 application/json GovernanceVersionOut (id*: integer; entity_type*: string; entity_id*: integer; version_number*: string; version_status*: string; effective_date*: date | null; expiry_date*: date | null; previous_version_id*: integer | null; published_by*: string | null; published_at*: date-time | null; created_at*: date-time | null); 422 application/json HTTPValidationError (detail: array[ValidationError])

### `POST /api/governance/archive` - Archive Governance Version
- **Path/query/header parameters:** none
- **Request body:** required application/json ArchiveRequest (version_id*: integer; archive_reason*: string; archived_by*: string)
- **Responses:** 200 application/json object; 422 application/json HTTPValidationError (detail: array[ValidationError])

### `POST /api/governance/rollback` - Rollback Governance Version
- **Path/query/header parameters:** none
- **Request body:** required application/json RollbackRequest (entity_type*: string; entity_id*: integer; version_id*: integer; rolled_back_by*: string; remarks: string | null)
- **Responses:** 200 application/json GovernanceVersionOut (id*: integer; entity_type*: string; entity_id*: integer; version_number*: string; version_status*: string; effective_date*: date | null; expiry_date*: date | null; previous_version_id*: integer | null; published_by*: string | null; published_at*: date-time | null; created_at*: date-time | null); 422 application/json HTTPValidationError (detail: array[ValidationError])

### `GET /api/governance/history/{entityId}` - Governance History
- **Path/query/header parameters:** path `entityId` (integer, required); query `entity_type` (string | null, optional)
- **Request body:** none
- **Responses:** 200 application/json array[PublicationHistoryOut]; 422 application/json HTTPValidationError (detail: array[ValidationError])

### `GET /api/governance/search` - Governance Search
- **Path/query/header parameters:** query `q` (string, required); query `entity_type` (string | null, optional); query `limit` (integer, optional, default=20)
- **Request body:** none
- **Responses:** 200 application/json array[GovernanceSearchOut]; 422 application/json HTTPValidationError (detail: array[ValidationError])

### `GET /api/governance/version/{entityId}` - Governance Versions
- **Path/query/header parameters:** path `entityId` (integer, required); query `entity_type` (string | null, optional)
- **Request body:** none
- **Responses:** 200 application/json array[GovernanceVersionOut]; 422 application/json HTTPValidationError (detail: array[ValidationError])

## Agent 8 - Compliance Copilot

### `POST /api/copilot/chat` - Chat
- **Path/query/header parameters:** none
- **Request body:** required application/json CopilotChatRequest (question*: string)
- **Responses:** 200 application/json CopilotChatResponse (answer*: string; sources*: array[CopilotSource]; confidence_score*: number); 422 application/json HTTPValidationError (detail: array[ValidationError])

### `POST /api/copilot/search` - Search
- **Path/query/header parameters:** none
- **Request body:** required application/json CopilotSearchRequest (query*: string; entity_type: string | null; limit: integer)
- **Responses:** 200 application/json CopilotSearchResponse (results*: array[CopilotSource]); 422 application/json HTTPValidationError (detail: array[ValidationError])

## Agent 9 - Personal Data Discovery

### `POST /api/data-discovery/scan` - Scan Sources
- **Path/query/header parameters:** none
- **Request body:** required application/json DataDiscoveryScanRequest (sources: array[enum(POSTGRESQL, FILES, BLOB)]; sample_rows: integer)
- **Responses:** 200 application/json DataDiscoveryScanOut (scan_id*: integer; status*: string; sources*: array[string]; summary*: object; started_at*: date-time; completed_at*: date-time | null); 422 application/json HTTPValidationError (detail: array[ValidationError])

### `GET /api/data-discovery/reports` - Reports
- **Path/query/header parameters:** query `limit` (integer, optional, default=100)
- **Request body:** none
- **Responses:** 200 application/json array[DataDiscoveryReportOut]; 422 application/json HTTPValidationError

### `GET /api/data-discovery/findings` - Findings
- **Path/query/header parameters:** query `scan_id`, `source`, `classification`, `risk`, and `limit` (optional)
- **Request body:** none
- **Responses:** 200 application/json array[DataDiscoveryFindingOut]; 422 application/json HTTPValidationError

### `GET /api/data-discovery/dashboard` - Dashboard
- **Path/query/header parameters:** none
- **Request body:** none
- **Responses:** 200 application/json DataDiscoveryDashboardOut

## Agent 10 - Repository Self-Healing

### `POST /api/self-healing/scan` - Scan Repository
- **Path/query/header parameters:** none
- **Request body:** none
- **Responses:** 200 application/json RepositoryScanOut (scanned*: integer; healthy*: integer; issues_detected*: integer; recovered*: integer; failed*: integer; skipped: boolean; statuses*: array[RepositoryHealthOut])

### `GET /api/self-healing/status` - Repository Status
- **Path/query/header parameters:** query `resource_type` (string | null, optional); query `limit` (integer, optional, default=200)
- **Request body:** none
- **Responses:** 200 application/json RepositoryStatusOut (total*: integer; healthy*: integer; issues*: integer; failed*: integer; resources*: array[RepositoryHealthOut]); 422 application/json HTTPValidationError (detail: array[ValidationError])

### `GET /api/self-healing/recovery-history` - Recovery History
- **Path/query/header parameters:** query `document_id` (integer | null, optional); query `limit` (integer, optional, default=100)
- **Request body:** none
- **Responses:** 200 application/json array[RecoveryActionOut]; 422 application/json HTTPValidationError (detail: array[ValidationError])

### `POST /api/self-healing/restore/{document_id}` - Restore Document
- **Path/query/header parameters:** path `document_id` (integer, required)
- **Request body:** none
- **Responses:** 200 application/json RestoreResultOut (document_id*: integer; issue_type*: string; detected_at*: date-time | null; recovery_status*: string; recovered_at*: date-time | null); 422 application/json HTTPValidationError (detail: array[ValidationError])

## Platform

### `GET /health` - Health
- **Path/query/header parameters:** none
- **Request body:** none
- **Responses:** 200 application/json schema not declared in OpenAPI
- **Runtime payload (response schema not declared):** Object: status ("ok"), app.
