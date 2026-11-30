# AeroComply API and Test Guide

Base URL: `http://localhost:8000`  
Interactive Swagger: `http://localhost:8000/docs`  
OpenAPI schema: `http://localhost:8000/openapi.json`

Start the backend from `backend/` with `python run.py`. Unless marked optional, request and response bodies use JSON. IDs in paths are database IDs; `doc_code` is the regulatory document's external code. `GET /health` is a minimal process check (`{status, app}`); `GET /api/health` also checks configured dependencies.

Install Python dependencies with `pip install -r requirements.txt`. The DGCA crawler also needs its Playwright browser binary; run `python -m playwright install chromium` once in the backend environment.

## Agents and responsibilities

| Agent | Responsibility | Main input | Main outputs |
|---|---|---|---|
| 1 — Regulatory Monitoring | Ingest, crawl supported public sources, version-check and store source regulations | Regulator, source URL, document metadata | Registered documents, events, health and scan status |
| 2 — Obligation Extraction | Extract mandatory clauses and obligations from a registered document | `document_id`, optional re-extraction/background flags | Obligations, extraction metrics and warnings |
| 3 — Policy & Control Mapping | Index the enterprise repository and map obligations to policies, controls and systems | Enterprise files, `doc_code` or obligation IDs | Mappings, evidence, relevance and affected assets |
| 4 — Gap Assessment | Assess policy/control coverage against obligations | `document_id`, optional force/background flags | Risk-rated gaps, coverage, recommendations and statistics |
| 5 — Policy Drafting | Draft policy/SOP/control updates grounded in an assessed gap and mapped policy | `document_id`, `obligation_id`, optional mapped policy code | Agent 7 DRAFT knowledge version and staged company DOCX |
| 6 — Human Review | Queue, assign, approve, reject or request changes on AI-created records | Entity type/ID, reviewer decisions | Review state, lifecycle state, comments and audit trail |
| 7 — Knowledge Governance | Version, schedule, publish, supersede, archive and roll back approved knowledge | Entity/version metadata and Agent 6 review ID | Governed knowledge, publication history and archived company DOCX |
| 8 — Compliance Copilot | Search and answer from effective, published Agent 7 knowledge | Compliance question or search query | Grounded answer, citations and retrieval confidence |
| 9 — Personal Data Discovery | Scan configured database, file and blob sources for personal-data indicators | Sources and bounded sample size | Scan report, findings and risk classifications |
| 10 — Self-Healing Repository | Verify regulatory sources, enterprise repository files and published-knowledge embeddings | Registered source records and repository inventory | Health status, detected issues and recovery history |

Regulatory crawl coverage is source-specific: DGCA uses its public Air Transport Circular listing, and CERT-In follows its latest yearly advisory archive. IATA circulars and standards require member access; public pressroom releases are non-binding and are deliberately not ingested as compliance rules. BCAS, ICAO and DPDP remain unsupported by automated crawling; use Agent 1 ingest with an authorized, directly reachable official URL for manual registration.

## Database and configuration

The backend uses PostgreSQL through async SQLAlchemy (`DATABASE_URL`, with `POSTGRES_DSN` also accepted). Agent 3 uses the same database setting through its own repository connector. PostgreSQL's `vector` extension is required; the earlier schema migrations enable it.

| Migration | Main tables / changes |
|---|---|
| `sql/001_base_schema.sql` | `regulatory_documents`, `compliance_obligations`, `agent_audit_logs` |
| `sql/002_agent3_policy_control_mapping.sql` | `enterprise_documents`, `enterprise_chunks`, `systems`, `controls`, `control_system_links`, `obligation_mappings`, `embedding_cache`, vector indexes |
| `sql/003_agent4_gap_assessment.sql` | Control evidence fields and `compliance_gap_assessments` |
| `sql/004_agent5_impact_assessment.sql` | `regulation_obligation_versions`, `regulation_change_impacts`, `remediation_tasks`, `regulation_impact_runs` |
| `sql/005_agent6_compliance_review.sql` | `review_requests`, `review_comments`, `approval_audit_log`, lifecycle columns on reviewable entities |
| `sql/006_agent7_knowledge_governance.sql` | `knowledge_versions`, `publication_history`, `knowledge_archive` |
| `sql/007_agent8_compliance_copilot.sql` | `knowledge_embeddings` with 1536-dimension pgvector embeddings |
| `sql/008_agent9_repository_self_healing.sql` | `repository_health_status` and `repository_recovery_actions` |
| `sql/009_agent10_data_discovery.sql` | Personal-data discovery scan/report/finding tables |
| `sql/010_agent5_policy_drafting.sql` | Knowledge-version lifecycle/review support and policy-draft source index |
| `sql/011_agent3_mapping_review_ids.sql` | Exposes mapping IDs in the Agent 3 impact view so proposed mappings can be reviewed from the UI |

Apply migrations in numeric order, once, before testing their corresponding APIs. Agent 8 requires migrations 005–007 and published Agent 7 versions linked to an Agent 6 review whose status is `APPROVED` or `PUBLISHED`. Its retrieval also checks effective/expiry dates and the embedding index's `published` flag.

Configure `.env` for `DATABASE_URL`, `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_KEY`, `AZURE_OPENAI_DEPLOYMENT` (the chat-model deployment name), and `AZURE_OPENAI_EMBEDDING_DEPLOYMENT` (text-embedding-3-small deployment). Configure `AZURE_STORAGE_CONNECTION_STRING`, `REGULATORY_BLOB_CONTAINER=regulatory-docs`, and `BASE_BLOB_CONTAINER=knowledge-base`. Agent 3 combines the `knowledge-base` blob policies with `ENTERPRISE_LOCAL_PATH` (or its configured blob source for registers). There is no global authentication dependency on these APIs; Agent 6's development actor headers are placeholders, not identity verification.
`GET /api/health` reports configured deployment names, not Azure availability. Confirm the deployment names exist in that Azure OpenAI resource. In particular, an Azure 404 saying “deployment ... does not exist” is a configuration/deployment problem, not an extraction result. `REGULATORY_CRAWL_ENABLED` defaults to true, but the scheduler waits `REGULATORY_CRAWL_INTERVAL_SECONDS` (default 86400) before its first scheduled crawl; use `POST /api/crawl/trigger` to crawl immediately.
Provider API failures return HTTP 502 (`ai_deployment_not_found` for a missing Azure deployment, otherwise `ai_provider_error`) instead of an opaque HTTP 500.

## API reference

### Agent 1 — Regulatory Monitoring (`/api`)

| Method and path | Request parameters | Response / behavior |
|---|---|---|
| `GET /api/health` | None | `status`, database/blob connectivity, storage mode, watchdog state, configured LLM/embedding deployment names, timestamp; deployment availability is not probed |
| `GET /api/documents` | Query: `regulator?`, `status?` | `{total, documents[]}`; each document includes metadata and `obligation_count` |
| `GET /api/documents/{doc_code}/obligations` | Path: `doc_code` | Document status and `obligations[]` |
| `DELETE /api/documents/{doc_code}` | Path: `doc_code` | Permanently deletes the regulatory document and blob; database cascades remove linked obligations, mappings and gap assessments. The audit event is retained. |
| `GET /api/audit-logs` | Query: `limit` (1–200, default 20), `doc_code?` | `{logs[]}` with event type, document code, details and timestamp |
| `POST /api/ingest` | JSON: `doc_code`, `filename`, `regulator`, `title`, `source_url`, `wait` (default false) | Registered/updated/unchanged event, document ID, content hash and format. `wait=true` returns extraction results after pipeline execution; otherwise extraction is scheduled. |
| `POST /api/demo/upload-regulation` | Multipart: `file`, `regulator`, optional `title` | Stores a PDF, DOCX, or HTML regulatory file (limited by `SOURCE_MAX_BYTES`). Demo Mode then runs Agents 2–4 sequentially. Returns the same ingest metadata as `/api/ingest`. Requires `DEMO_ENDPOINTS_ENABLED=true`; manual uploads cannot be restored automatically from a regulator URL. |
| `POST /api/crawl/trigger` | JSON: `regulators[]` (default all six named regulators), `max_items` (1–20, default 2) | Crawl targets, unsupported regulators, processed count and per-regulator ingest results; DGCA/CERT-In ingest public regulatory sources; IATA reports that no public circular is available rather than ingesting news |
| `POST /api/watchdog/scan` | None | Integrity scan counts and per-document heal actions |
| `POST /api/demo/simulate-delete` | JSON: `doc_code` | Deletes only the demo blob; it deliberately retains the database document record so Agent 1's watchdog can restore the blob. Use `DELETE /api/documents/{doc_code}` for permanent deletion. |

Example ingest:

```json
{
  "doc_code": "DGCA_CAR_API_Retention",
  "filename": "DGCA_CAR_API_Retention.pdf",
  "regulator": "DGCA",
  "title": "Passenger API Retention",
  "source_url": "https://example.gov/regulation.pdf",
  "wait": true
}
```

`source_url` must be reachable and satisfy the configured source-host policy. The hidden `/api/demo/sources/{filename}` route is for offline development, not an OpenAPI endpoint.

Upload a local regulatory file from Demo Mode (the page runs extraction, mapping, and gap analysis after storage):

```bash
curl -X POST "http://localhost:8000/api/demo/upload-regulation" \
  -F "regulator=DGCA" \
  -F "title=Passenger Safety Regulation" \
  -F "file=@./regulation.pdf"
```

Trigger a crawl immediately (the periodic job is delayed by its configured interval):

```bash
curl -X POST "http://localhost:8000/api/crawl/trigger" \
  -H "Content-Type: application/json" \
  -d '{"regulators":["DGCA","CERT-IN","IATA","BCAS"],"max_items":1}'
```

Expect DGCA/CERT-In results, IATA's `NO_PUBLIC_DOCUMENTS` result, and BCAS in `not_supported`; `total_processed` counts only successful `NEW_DOC`, `DOC_UPDATED` or `DOC_UNCHANGED` ingests.

### Agent 2 — Obligation Extraction (`/api/obligations`)

| Method and path | Request parameters | Response / behavior |
|---|---|---|
| `POST /api/obligations/extract/{document_id}` | Query: `force=false`, `run_in_background=false` | Synchronous extraction summary (status, extracted obligations, failures, usage, warnings); background mode returns HTTP 202 `{document_id, status, message}` |
| `GET /api/obligations/document/{document_id}` | Path: `document_id` | Array of obligation records including clause, text, type, owner, severity, citation, confidence and mapping status |

Extraction can automatically queue Agent 3 mapping when enabled in settings. A document must first exist from Agent 1.

### Agent 3 — Policy & Control Mapping (`/api/mapping`)

| Method and path | Request parameters | Response / behavior |
|---|---|---|
| `POST /api/mapping/ingest` | None | Indexes enterprise policies, controls and systems; unchanged files are skipped |
| `POST /api/mapping/map/pending` | Query: `limit?` | Processes pending obligations and returns mapping counts/results |
| `POST /api/mapping/map/document/{doc_code}` | Path: `doc_code` | Maps obligations for that regulatory document |
| `POST /api/mapping/map/obligations` | JSON: `obligation_ids: int[]` | Maps the specified obligation IDs |
| `GET /api/mapping/repository` | None | Active indexed enterprise documents (policies/SOPs) and active control/system registers, including source versions and linked-obligation counts |
| `GET /api/mapping/impact/{doc_code}` | Path: `doc_code` | Per obligation, returns matched `policies[]`, `controls[]`, and `systems[]`, including relevance and rationale |
| `PATCH /api/mapping/mappings/{mapping_id}` | JSON: `review_status` = `PROPOSED`, `CONFIRMED`, or `REJECTED` | Mapping ID and updated review status |

The repository includes clearly labeled sandbox-only airline policy/SOP examples plus demo control/system registers under `sample_data/enterprise/`. With `ENTERPRISE_LOCAL_PATH=./sample_data/enterprise`, call `POST /api/mapping/ingest` to index them. These fixtures are not real airline requirements or procedures; do not use them in production. The CARE Airlines policy DOCX is indexed from `knowledge-base/policies/`; staged company-policy DOCX drafts are stored under `knowledge-base/policies/drafts/` and are not indexed as approved policies.

### Agent 4 — Compliance Gap Assessment (`/api/gaps`)

| Method and path | Request parameters | Response / behavior |
|---|---|---|
| `POST /api/gaps/analyze/{document_id}` | Query: `force=false`, `run_in_background=false` | Gap analysis summary with coverage/risk statistics and assessments; background mode returns HTTP 202 accepted response |
| `GET /api/gaps/{document_id}` | Query: `risk_rating?` (`CRITICAL/HIGH/MEDIUM/LOW`), `gap_type?` | Stored report with aggregate statistics and assessments |

Assessments include `risk_rating`, `risk_score`, `coverage_score`, observation, recommendation, confidence and `needs_review`. Obligations whose mapping is pending are reported rather than assessed.

### Agent 5 — Policy Drafting (`/api/policy-drafts`)

| Method and path | Request parameters | Response / behavior |
|---|---|---|
| `POST /api/policy-drafts/{document_id}` | JSON: `obligation_id`, required `effective_date`, optional `policy_doc_code`, `expiry_date`, and `new_policy_section` (default `false`) | HTTP 201 policy/SOP/control draft stored as a `DRAFT` Agent 7 knowledge version; returns source citations and review/publish next steps |

Prerequisites: the obligation must belong to the document and have a non-compliant Agent 4 gap. By default, it must also have a non-contextual mapping to an active policy section. Set `new_policy_section=true` and provide an active `policy_doc_code` to propose a new section when no existing section is mapped; the model receives the target policy's section headings, and the draft is explicitly marked as a new, unmapped proposal. The draft endpoint invokes the configured Azure OpenAI deployment.
The Policy Drafts UI stages a DOCX under `knowledge-base/policies/drafts/` and automatically submits the Agent 5 version for its first Agent 6 review. The approval automatically creates an editable company KB version and a second review assigned to a different reviewer. The approved canonical DOCX remains unchanged until that second review is approved and the effective date arrives. The governance scheduler then archives the previous policy under `knowledge-base/policies/archive/`, promotes the approved draft, and asks Agent 3 to re-index it. An Agent 5 draft cannot be published directly through Agent 7.

Example (replace IDs with values from the previous responses):

```bash
curl -X POST "http://localhost:8000/api/policy-drafts/123" \
  -H "Content-Type: application/json" \
  -d '{"obligation_id":456,"effective_date":"YYYY-MM-DD"}'
```

For an obligation with no existing policy-section mapping, explicitly choose a policy and request a new section:

```bash
curl -X POST "http://localhost:8000/api/policy-drafts/123" \
  -H "Content-Type: application/json" \
  -d '{"obligation_id":456,"policy_doc_code":"CARE_AIRLINES_ENTERPRISE_POLICY_KNOWLEDGE_BASE","new_policy_section":true,"effective_date":"YYYY-MM-DD"}'
```

For direct API clients, use the returned `version_id` to submit the Agent 5 draft for its first Agent 6 review. The Policy Drafts UI does this automatically. Approval queues the second-stage company KB review:

```bash
curl -X POST "http://localhost:8000/api/reviews/create" \
  -H "Content-Type: application/json" -H "X-Actor: analyst-1" -H "X-Actor-Role: ANALYST" \
  -d '{"entity_type":"KNOWLEDGE_VERSION","entity_id":789}'
curl -X POST "http://localhost:8000/api/reviews/start/REVIEW_ID" \
  -H "X-Actor: officer-1" -H "X-Actor-Role: COMPLIANCE_OFFICER"
curl -X POST "http://localhost:8000/api/reviews/approve/REVIEW_ID" \
  -H "Content-Type: application/json" -H "X-Actor: officer-1" -H "X-Actor-Role: COMPLIANCE_OFFICER" \
  -d '{"remarks":"Reviewed against the cited obligation."}'
```

Open **Approvals** in the UI, inspect the new company KB review, edit the proposed policy/SOP/control content or future effective date if needed, and download the staged DOCX for review. The second reviewer must differ from the first approver. Approve with that reviewer identity; the version is scheduled automatically and is not effective early. The UI's demo actor headers are placeholders, not authentication.

### Supplemental — Change Impact & Remediation

| Method and path | Request parameters | Response / behavior |
|---|---|---|
| `POST /api/impact-analysis/{document_id}` | Query: `force=false`, `run_in_background=false`, `compare_to_document_id?` | Comparison summary, impacts and tasks; background mode returns HTTP 202. A comparison document ID requires a synchronous run. |
| `GET /api/impact-analysis/{document_id}` | Query: `risk_rating?`, `change_type?` | Latest impact report with baseline, risk, impact list and task counts |
| `GET /api/remediation-tasks/{document_id}` | Query: `status?` (`OPEN/IN_PROGRESS/DONE/CANCELLED`), `priority?` (`CRITICAL/HIGH/MEDIUM/LOW`), `owner_team?` | Task report with status/priority/team rollups and task details |

Impact records include change type, old/new clause, affected controls/systems/teams, risk and confidence.

### Agent 6 — Compliance Officer Review (`/api/reviews`)

For review actions, the API reads `X-Actor` and `X-Actor-Role` headers. Roles are `SYSTEM`, `ANALYST`, `COMPLIANCE_OFFICER`, `SENIOR_COMPLIANCE_OFFICER`, and `CHIEF_COMPLIANCE_OFFICER`. Development environments have a default actor, but production must replace this placeholder identity mechanism with verified identity.

| Method and path | Request parameters | Response / behavior |
|---|---|---|
| `POST /api/reviews/create` | JSON: `entity_type`, `entity_id`, optional `assigned_reviewer`, `priority`, `due_at`, `notes`, `submitted_by` | HTTP 201 review record; sets the artifact to `IN_REVIEW` |
| `POST /api/reviews/create-bulk` | JSON: `document_id`, optional `entity_types[]`, `submitted_by` | Created and skipped counts/details for reviewable document artifacts |
| `GET /api/reviews/pending` | Query: `reviewer?`, `entity_type?`, `priority?`, `document_id?`, `overdue_only=false`, `include_rework=false`, `limit=50`, `offset=0` | Paged actionable review list |
| `GET /api/reviews/stats` | None | Counts by status, entity type and priority, overdue/escalated totals |
| `GET /api/reviews` | Query: `review_status?`, `reviewer?`, `entity_type?`, `priority?`, `document_id?`, `limit=50`, `offset=0` | Paged filtered review list |
| `POST /api/reviews/start/{review_id}` | Path ID; actor headers | Claims a review (`PENDING` → `UNDER_REVIEW`) |
| `POST /api/reviews/approve/{review_id}` | Optional JSON: `remarks?`, `publish?`; actor headers | Decision and resulting artifact status; publish defaults to configured behavior |
| `POST /api/reviews/reject/{review_id}` | JSON: `remarks` (5–4000 chars); actor headers | Rejection decision; artifact becomes rejected |
| `POST /api/reviews/request-changes/{review_id}` | JSON: `remarks` (5–4000 chars); actor headers | Sends artifact back for rework |
| `POST /api/reviews/resubmit/{review_id}` | Optional JSON: `remarks?`; actor headers | Re-queues changed content for review |
| `POST /api/reviews/publish/{review_id}` | Path ID; actor headers | Publishes an already-approved review |
| `POST /api/reviews/assign/{review_id}` | JSON: `reviewer`; actor headers | Reassigns an actionable review |
| `POST /api/reviews/escalate/{review_id}` | JSON: `reason`, optional `escalate_to`; actor headers | Escalates a review (senior officer only) |
| `POST /api/reviews/comment/{review_id}` | JSON: `text`, optional `comment_type`; actor headers | HTTP 201 comment record |
| `GET /api/reviews/{review_id}` | Path ID | Review, approved snapshot, comments and audit-chain integrity |
| `GET /api/reviews/{review_id}/audit` | Path ID | Append-only audit entries |
| `GET /api/reviews/{review_id}/audit/verify` | Path ID | Chain validity, entries checked and first broken entry ID |
| `POST /api/reviews/sla-check` | Actor headers; senior role | Runs overdue escalation sweep |

Review entities: `OBLIGATION`, `POLICY_MAPPING`, `GAP_ASSESSMENT`, `IMPACT_ANALYSIS`, `REMEDIATION`, and `KNOWLEDGE_VERSION`. The main response fields are review/entity IDs, status, assigned reviewer, due date, decision and publication fields, plus computed `overdue` where applicable.

### Agent 7 — Knowledge Governance (`/api/governance`)

| Method and path | Request parameters | Response / behavior |
|---|---|---|
| `GET /api/governance/policies` | None | Active indexed enterprise policy documents and section counts |
| `POST /api/governance/import-policy/{doc_code}` | JSON: `effective_date`, optional `expiry_date` | Copies the indexed policy into an Agent 7 `POLICY` knowledge version in `DRAFT`; repeated imports of unchanged text return the existing draft |
| `POST /api/governance/version` | JSON: `entity_type`, `entity_id`, `version`, `status`, optional `effective_date`, `expiry_date`, `previous_version_id`, `approved_review_id`, `content`, `search_text` | HTTP 201 version metadata. New status must be `DRAFT`, `REVIEW` or `APPROVED`; entity types: `REGULATION`, `CLAUSE`, `OBLIGATION`, `CONTROL`, `POLICY`, `GUIDANCE`. |
| `POST /api/governance/publish` | JSON: `version_id`, `published_by`, optional `remarks` | Publishes when effective; future-effective versions remain `APPROVED` and are scheduled. Existing published version is marked `SUPERSEDED`. Requires an approved Agent 6 review. |
| `POST /api/governance/archive` | JSON: `version_id`, `archive_reason`, `archived_by` | Archive record; only superseded/obsolete versions can be archived |
| `POST /api/governance/rollback` | JSON: `entity_type`, `entity_id`, `version_id`, `rolled_back_by`, optional `remarks` | Re-publishes a currently effective historical version and records rollback history |
| `GET /api/governance/history/{entityId}` | Path: entity ID; query: `entity_type?` | Publication/supersession/archive/rollback history |
| `GET /api/governance/search` | Query: `q`, optional `entity_type`, `limit` (1–100, default 20) | Published version metadata with semantic score |
| `GET /api/governance/version/{entityId}` | Path: entity ID; query: `entity_type?` | Version history, newest first |
| `GET /api/governance/knowledge-base/document` | None | Approved company DOCX text preview, filename, blob container and SHA-256 |
| `GET /api/governance/knowledge-base/document/download` | None | Downloads the approved DOCX |
| `GET /api/governance/knowledge-base/drafts/{version_id}/download` | Agent 7 knowledge version ID | Downloads that version's staged `-draft` DOCX |
| `PATCH /api/governance/drafts/{version_id}` | JSON: `review_id`, future `effective_date`, `policy_section`, optional `sop_update`, `control_update`, `action_plan[]`, `rationale`; actor headers | Edits a pending/rework second-stage company KB DOCX without changing the canonical policy |

Version responses contain `id`, entity/version identifiers, status, effective/expiry dates, previous version, publisher and timestamps. `content` is stored in the database but is not included in this response model.

For Agent 5 versions, Agent 7 rejects direct publication until the second-stage review for that exact version is approved. The scheduler retries approved review automation and publishes final company KB versions on their effective date. Before promotion it verifies the canonical file still matches the captured source hash, archives that prior file under its base version, and only then replaces the canonical DOCX. If the source changed while approval was pending, publication fails with a conflict instead of overwriting newer content. If re-indexing fails after publication, retry `POST /api/mapping/ingest`; the API reports this partial outcome explicitly.

### Company knowledge-base test

1. Put the user-approved file at `knowledge-base/policies/CARE Airlines Enterprise Policy Knowledge Base.docx` in the `knowledge-base` container. Configure `BASE_BLOB_CONTAINER=knowledge-base` and the storage connection string in the backend environment; do not put credentials in the React app.
2. Verify the backend can read it with `GET /api/governance/knowledge-base/document` and `GET /api/governance/knowledge-base/document/download`. The React app defaults to `http://localhost:8000`; run `npm run dev` from `airline-ai-assistant-ui/`. Set `VITE_API_BASE_URL` only when intentionally connecting to a different API. The Knowledge Hub's **Company policy DOCX** tab shows the extracted text/hash and offers the approved file download.
3. Run `POST /api/mapping/ingest`. Confirm the response lists `CARE_AIRLINES_ENTERPRISE_POLICY_KNOWLEDGE_BASE` under `indexed` or `unchanged`. This indexes the blob document alongside the local control/system registers.
4. To make the existing company policy available to Agent 8, open **Policy Drafts**, import the indexed CARE Airlines policy, submit its `version_id` for Agent 6 review, approve it, then publish it through Agent 7. Ask the Copilot a question answerable from that policy and verify its response cites the published version. Importing does not itself approve or publish the policy.
5. Follow the Agent 1–4 test path to obtain an assessed non-compliant gap. Use the existing mapped-section path when an appropriate mapping exists; otherwise explicitly request a new policy section for the selected active company policy.
6. Download the draft from the Policy Drafts screen or `GET /api/governance/knowledge-base/drafts/{version_id}/download`. Confirm the approved company policy remains unchanged and that the draft includes the proposed amendment, action plan and source citation.
7. Submit and approve the Agent 5 version through Agent 6. Confirm a second company KB review appears. Edit the draft and effective date in **Approvals**, then start and approve it using a different reviewer identity. Confirm the approved canonical DOCX remains unchanged before the scheduled effective date.
8. After the effective date, confirm the scheduler promotes the staged DOCX, archives the previous canonical file under `knowledge-base/policies/archive/`, and Agent 3 indexes the updated company policy. Do not call `POST /api/governance/publish` for the original Agent 5 draft.

### Agent 8 — Compliance Copilot (`/api/copilot`)

| Method and path | Request parameters | Response / behavior |
|---|---|---|
| `POST /api/copilot/chat` | JSON: `question` (1–2000 chars) | `{answer, sources[], confidence_score}`. If out of scope or no qualifying evidence, answer is `No approved compliance evidence found.` |
| `POST /api/copilot/search` | JSON: `query`, optional `entity_type`, `limit` (1–20, default 6) | `{results[]}` with entity/version, regulation, clause, policy, control and retrieval confidence |

Copilot sources must be published Agent 7 versions with a linked Agent 6 review in `APPROVED`/`PUBLISHED` status, effective today and not expired. Azure OpenAI embeddings retrieve the top-K evidence; the configured chat model is prompted to use that evidence only. A keyword/intent guard rejects unrelated chat requests before generation. Citations show “Not specified in approved evidence” when a source does not contain a regulation, clause, policy or control field. The Policy Drafts screen can import an indexed policy for review, or draft an update from an assessed gap, and then guide the reviewer through Agent 6 approval and Agent 7 publication.

### Agent 9 — Personal Data Discovery (`/api/data-discovery`)

| Method and path | Request parameters | Response / behavior |
|---|---|---|
| `POST /api/data-discovery/scan` | JSON: `sources[]` (`POSTGRESQL`, `FILES`, `BLOB`), `sample_rows` | Starts a bounded data-discovery scan; returns scan ID/status |
| `GET /api/data-discovery/reports` | Query: `limit` | Recent scans |
| `GET /api/data-discovery/findings` | Query: optional `scan_id`, `source`, `classification`, `risk`, `limit` | Detected data fields/findings |
| `GET /api/data-discovery/dashboard` | None | Aggregate classification/risk counts and latest scan |

Only run scans against databases, files and blobs you are authorized to inspect. Use a disposable test database and non-sensitive sample data for validation.

### Agent 10 — Self-Healing Repository (`/api/self-healing`)

| Method and path | Request parameters | Response / behavior |
|---|---|---|
| `POST /api/self-healing/scan` | None | Scans all registered regulatory documents against their source URLs, checks approved enterprise repository files/registers, and repairs missing published-knowledge embeddings; returns counts and resource statuses |
| `GET /api/self-healing/status` | Query: `resource_type?`, `limit` (1–1000, default 200) | Current health rows with resource/document IDs, issue type, expected/actual hashes, detection/recovery timestamps and details |
| `GET /api/self-healing/recovery-history` | Query: `document_id?`, `limit` (1–1000, default 100) | Recovery actions newest first |
| `POST /api/self-healing/restore/{document_id}` | Path: registered regulatory document ID | Validates and fetches its source, restores blob storage, records recovery, and schedules re-extraction if content/storage was changed |

Issue types include `MISSING`, `CORRUPTED`, `MODIFIED`, `SOURCE_UNAVAILABLE`, and embedding issues. Recovery status is `HEALTHY`, `RECOVERED`, `FAILED`, or `NOT_RECOVERABLE`. The scheduler runs every 1800 seconds by default (`SELF_HEALING_REPOSITORY_INTERVAL_SECONDS`). Missing policy/control-register files are detected and recorded; unlike regulatory documents, these sources do not have a source URL configured for restoration. Agent 3 re-indexes repository changes when possible. The Agent 1 watchdog continues its separate, more frequent blob-integrity scan.

## Recommended API test sequence

1. **Prepare configuration and database:** use a dedicated disposable PostgreSQL + pgvector database, set Azure/storage settings and the enterprise repository path, then apply SQL migrations `001` through `011` in order. Never use a production database for these tests.
2. **Start and check the service:** run `python run.py`; call `GET /api/health`. Confirm database/blob connectivity and the deployment names. Then make a low-cost model-backed test request to verify the configured Azure deployments; health itself does not test deployment availability.
3. **Load Agent 3 reference data:** call `POST /api/mapping/ingest` so policies, controls and systems are searchable before mapping.
   The bundled `AeroComply_Airline_Compliance_Policy_v1_APPROVED.md` and demo registers are test-only fixtures, not an actual carrier policy.
4. **Exercise Agent 1 immediately:** call `POST /api/crawl/trigger` for `DGCA`, `CERT-IN`, and `IATA`; check `not_supported`, `total_processed`, and each result. DGCA and CERT-In should ingest public documents; IATA should report `NO_PUBLIC_DOCUMENTS` because its circulars are member-restricted. A `FAILED` result must not be counted as processed. BCAS/ICAO/DPDP remain unsupported. Or register a reachable official source with `POST /api/ingest` and `wait=true`; verify documents, obligations and audit logs.
5. **Verify Agents 2–4:** inspect extraction output; if not automatically run, call extraction, mapping, then gap analysis in order. Check `GET /api/mapping/impact/{doc_code}` and `GET /api/gaps/{document_id}`. Validate Azure deployment configuration before treating an extraction failure as an agent logic failure.
6. **Verify Agent 5:** choose an obligation with an identified gap. For a mapped active policy section, post its `obligation_id` and ISO `effective_date` to `/api/policy-drafts/{document_id}`. To propose a new section, also send `new_policy_section: true` and an active company `policy_doc_code`. Confirm response `version_status: DRAFT`, source citations, the staged DOCX, and the corresponding Agent 7 version. Impact analysis is an additional workflow at `/api/impact-analysis/{document_id}`, not Agent 5 policy drafting.
7. **Review through Agents 6–7:** approve the first `KNOWLEDGE_VERSION` review. Confirm the system creates an editable company KB draft and a second review. Use a distinct authorized reviewer for that second review, verify the future effective date, and approve it. The scheduler publishes on that date, archives the prior DOCX, and re-indexes the company policy. Direct publication of the original Agent 5 version is rejected.
   To make the baseline company policy available to Copilot, open the UI's `/drafts` page, select the indexed policy, import it, review the displayed text, submit it to Agent 6, start the officer review, approve with remarks, and publish via Agent 7. This approval UI uses demo identity headers; replace them with authenticated identities before production.
8. **Test Agent 8 last:** call `/api/copilot/search` to verify eligible evidence is indexed, then `/api/copilot/chat`. Try an unrelated or unsupported question and a question with no matching published evidence; chat should return the no-evidence message. Search with no matches should return `{results: []}`.
9. **Test Agent 9:** scan only disposable/authorized data with `POST /api/data-discovery/scan`; inspect `/api/data-discovery/findings`, `/reports`, and `/dashboard`.
10. **Test Agent 10:** call `POST /api/self-healing/scan`; inspect `/api/self-healing/status` and `/api/self-healing/recovery-history`. To verify Agent 1 blob restoration, delete a development blob through `/api/demo/simulate-delete`, confirm the database document remains, then call `/api/watchdog/scan` or wait for its scan. For permanent deletion, use `DELETE /api/documents/{doc_code}` and confirm it disappears from `GET /api/documents`; this also removes linked obligations and related cascaded records.
11. **Check operations:** inspect `GET /api/audit-logs`, Agent 6 audit verification, and service logs for crawl/extraction errors.

Do not treat Agent 1–5 lifecycle records as Copilot knowledge automatically: Agent 7 version creation/publication is a separate step, and Copilot intentionally searches only the governed published-version index.

## Example review and Copilot requests

Create a version after receiving an approved review ID:

```json
{
  "entity_type": "OBLIGATION",
  "entity_id": 101,
  "version": "v1.0",
  "status": "APPROVED",
  "effective_date": "2026-11-28",
  "approved_review_id": 12,
  "content": {
    "regulation": "DGCA_CAR_API_Retention",
    "clause_ref": "4.2",
    "obligation_text": "Retain passenger API records for the required period."
  },
  "search_text": "DGCA passenger API retention clause 4.2"
}
```

Copilot chat request:

```json
{
  "question": "What does DGCA require for passenger API retention?"
}
```

## Local UI validation and judges demo

Use a dedicated development database and approved demo data. Do not point the UI at production: Agent 5–7 workflows write drafts/reviews/publications, Agent 9 scans configured data sources, and Agent 10 can fetch sources or repair embeddings.

### Start locally

In PowerShell, start the backend in one terminal:

```powershell
Set-Location .\backend
python run.py
```

In a second terminal, start the UI:

```powershell
Set-Location .\airline-ai-assistant-ui
npm ci       # first setup only
npm run dev
```

The UI API client defaults to `http://localhost:8000`. To use another local API, set `$env:VITE_API_BASE_URL='http://localhost:8000'` before `npm run dev`; Vite reads this setting at startup. Check `http://localhost:8000/api/health` and the UI pages before running any model-backed operation. API health confirms configured dependencies, not Azure model availability.

### Safe verification

From `backend/`, run the isolated unit coverage for Agents 1–10 and supplemental impact analysis:

```powershell
python -m pytest -q `
  tests/test_agent1_units.py tests/test_regulatory_crawler_units.py `
  tests/test_agent2_units.py tests/test_agent3_units.py tests/test_agent4_units.py `
  tests/test_policy_drafting_service_units.py tests/test_review_agent_units.py `
  tests/test_knowledge_governance_agent_units.py tests/test_policy_import_units.py `
  tests/test_agent8_units.py tests/test_agent9_units.py tests/test_agent10_units.py `
  tests/test_impact_analyzer_units.py `
  -k "not parse_and_split_sample and not chunker_keeps_clause_refs"
```

These are mocked/unit tests and do not call Azure, scan configured sources, or write to a database. The filter excludes three sample-dependent tests because the corresponding PDF/HTML/policy fixtures are not present in the checkout. Build the UI from `airline-ai-assistant-ui/` with `npm run build`. In the UI, confirm the Agents 1–8 workflow pages load, **Personal data discovery** shows Agent 9, and **Repository health** includes the Agent 10 scan and its development-environment confirmation. The Agent 1 watchdog restore test is separate.

For manual Agent 9 validation, choose only authorized, disposable sources and the smallest useful sample limit; findings retain field metadata/counts, not raw sampled values. Optional AI validation remains disabled by default. Agent 10 scans registered regulatory sources and enterprise files and may repair embeddings, so run it only against a disposable environment. Do not trigger repeated ingestion/reindexing during UI checks: unchanged Agent 3 content is cached, while new/changed content can incur embedding cost.

### Suggested judges walkthrough

1. Use a preloaded development database and confirm the CARE Airlines policy is already indexed and published through Agent 6/7. This avoids paying to re-embed the same document during the demonstration.
2. Show the regulatory dashboard/feed, then a prepared obligation, its policy/control mapping, and gap analysis (Agents 1–4). Prefer preloaded records over a live crawl.
3. Generate one policy draft from a prepared gap (Agent 5), then demonstrate review and publication through Agents 6–7. Explain that AI output remains a draft until an officer approves it.
4. Ask Copilot one question answerable from the published CARE policy and point out its citations. Then ask an unrelated question such as “What is the Sun?” to demonstrate that it refuses to invent a compliance answer without approved evidence.
5. If the demo database has a harmless synthetic source, run one small Agent 9 scan. Show Agent 10 only after confirming its source configuration is non-production; otherwise use the unit-test output rather than initiating a live repository scan.

Token controls are conservative defaults: Agent 2/4 completion caps are 900 tokens, Agent 5 is 1,400, impact analysis is 1,000, and Agent 8 is 900 with an 8,000-character evidence-context limit. Agent 3 uses fewer retrieved candidates and shorter snippets, larger chunks with less overlap, and skips unchanged files. Keep the existing hash-based caches; re-index only when source content changes.
