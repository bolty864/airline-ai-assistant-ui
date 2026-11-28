# AeroComply API and Test Guide

Base URL: `http://localhost:8000`  
Interactive Swagger: `http://localhost:8000/docs`  
OpenAPI schema: `http://localhost:8000/openapi.json`

Start the backend from `backend/` with `python run.py`. Unless marked optional, request and response bodies use JSON. IDs in paths are database IDs; `doc_code` is the regulatory document's external code. `GET /health` is a minimal process check (`{status, app}`); `GET /api/health` also checks configured dependencies.

## Agents and responsibilities

| Agent | Responsibility | Main input | Main outputs |
|---|---|---|---|
| 1 — Regulatory Monitoring | Ingest, crawl, version-check, store and self-heal source regulations | Regulator, source URL, document metadata | Registered documents, events, health and scan status |
| 2 — Obligation Extraction | Extract mandatory clauses and obligations from a registered document | `document_id`, optional re-extraction/background flags | Obligations, extraction metrics and warnings |
| 3 — Policy & Control Mapping | Index the enterprise repository and map obligations to policies, controls and systems | Enterprise files, `doc_code` or obligation IDs | Mappings, evidence, relevance and affected assets |
| 4 — Gap Assessment | Assess policy/control coverage against obligations | `document_id`, optional force/background flags | Risk-rated gaps, coverage, recommendations and statistics |
| 5 — Impact & Remediation | Compare regulation versions and derive affected controls/systems and tasks | `document_id`, optional comparison document | Change impacts, risk, remediation tasks |
| 6 — Human Review | Queue, assign, approve, reject or request changes on AI-created records | Entity type/ID, reviewer decisions | Review state, lifecycle state, comments and audit trail |
| 7 — Knowledge Governance | Version, publish, supersede, archive and roll back approved knowledge | Entity/version metadata and Agent 6 review ID | Published knowledge, publication history and archive records |
| 8 — Compliance Copilot | Search and answer from effective, published Agent 7 knowledge | Compliance question or search query | Grounded answer, citations and retrieval confidence |
| 9 — Self-Healing Repository | Verify regulatory sources, enterprise repository files and published-knowledge embeddings | Registered source records and repository inventory | Health status, detected issues and recovery history |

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

Apply migrations in numeric order, once, before testing their corresponding APIs. Agent 8 requires migrations 005–007 and published Agent 7 versions linked to an Agent 6 review whose status is `APPROVED` or `PUBLISHED`. Its retrieval also checks effective/expiry dates and the embedding index's `published` flag.

Configure `.env` for `DATABASE_URL`, `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_KEY`, `AZURE_OPENAI_DEPLOYMENT` (GPT-4o deployment), and `AZURE_OPENAI_EMBEDDING_DEPLOYMENT` (text-embedding-3-small deployment). Configure storage settings for Agent 1 and `ENTERPRISE_SOURCE` / `ENTERPRISE_LOCAL_PATH` (or blob settings) for Agent 3. There is no global authentication dependency on these APIs; Agent 6's development actor headers are placeholders, not identity verification.

## API reference

### Agent 1 — Regulatory Monitoring (`/api`)

| Method and path | Request parameters | Response / behavior |
|---|---|---|
| `GET /api/health` | None | `status`, database/blob connectivity, storage mode, watchdog state, LLM configured flag, timestamp |
| `GET /api/documents` | Query: `regulator?`, `status?` | `{total, documents[]}`; each document includes metadata and `obligation_count` |
| `GET /api/documents/{doc_code}/obligations` | Path: `doc_code` | Document status and `obligations[]` |
| `GET /api/audit-logs` | Query: `limit` (1–200, default 20), `doc_code?` | `{logs[]}` with event type, document code, details and timestamp |
| `POST /api/ingest` | JSON: `doc_code`, `filename`, `regulator`, `title`, `source_url`, `wait` (default false) | Registered/updated/unchanged event, document ID, content hash and format. `wait=true` returns extraction results after pipeline execution; otherwise extraction is scheduled. |
| `POST /api/crawl/trigger` | JSON: `regulators[]` (default `DGCA`, `CERT-IN`), `max_items` (1–20, default 2) | Crawl targets, unsupported regulators, processed count and per-regulator ingest results |
| `POST /api/watchdog/scan` | None | Integrity scan counts and per-document heal actions |
| `POST /api/demo/simulate-delete` | JSON: `doc_code` | Simulates a blob deletion when demo endpoints are enabled |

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
| `GET /api/mapping/impact/{doc_code}` | Path: `doc_code` | Per obligation, returns matched `policies[]`, `controls[]`, and `systems[]`, including relevance and rationale |
| `PATCH /api/mapping/mappings/{mapping_id}` | JSON: `review_status` = `PROPOSED`, `CONFIRMED`, or `REJECTED` | Mapping ID and updated review status |

### Agent 4 — Compliance Gap Assessment (`/api/gaps`)

| Method and path | Request parameters | Response / behavior |
|---|---|---|
| `POST /api/gaps/analyze/{document_id}` | Query: `force=false`, `run_in_background=false` | Gap analysis summary with coverage/risk statistics and assessments; background mode returns HTTP 202 accepted response |
| `GET /api/gaps/{document_id}` | Query: `risk_rating?` (`CRITICAL/HIGH/MEDIUM/LOW`), `gap_type?` | Stored report with aggregate statistics and assessments |

Assessments include `risk_rating`, `risk_score`, `coverage_score`, observation, recommendation, confidence and `needs_review`. Obligations whose mapping is pending are reported rather than assessed.

### Agent 5 — Impact Analysis & Remediation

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

Review entities: `OBLIGATION`, `POLICY_MAPPING`, `GAP_ASSESSMENT`, `IMPACT_ANALYSIS`, `REMEDIATION`. The main response fields are review/entity IDs, status, assigned reviewer, due date, decision and publication fields, plus computed `overdue` where applicable.

### Agent 7 — Knowledge Governance (`/api/governance`)

| Method and path | Request parameters | Response / behavior |
|---|---|---|
| `POST /api/governance/version` | JSON: `entity_type`, `entity_id`, `version`, `status`, optional `effective_date`, `expiry_date`, `previous_version_id`, `approved_review_id`, `content`, `search_text` | HTTP 201 version metadata. New status must be `DRAFT`, `REVIEW` or `APPROVED`; entity types: `REGULATION`, `CLAUSE`, `OBLIGATION`, `CONTROL`, `POLICY`, `GUIDANCE`. |
| `POST /api/governance/publish` | JSON: `version_id`, `published_by`, optional `remarks` | Publishes when effective; future-effective versions remain `APPROVED` and are scheduled. Existing published version is marked `SUPERSEDED`. Requires an approved Agent 6 review. |
| `POST /api/governance/archive` | JSON: `version_id`, `archive_reason`, `archived_by` | Archive record; only superseded/obsolete versions can be archived |
| `POST /api/governance/rollback` | JSON: `entity_type`, `entity_id`, `version_id`, `rolled_back_by`, optional `remarks` | Re-publishes a currently effective historical version and records rollback history |
| `GET /api/governance/history/{entityId}` | Path: entity ID; query: `entity_type?` | Publication/supersession/archive/rollback history |
| `GET /api/governance/search` | Query: `q`, optional `entity_type`, `limit` (1–100, default 20) | Published version metadata with semantic score |
| `GET /api/governance/version/{entityId}` | Path: entity ID; query: `entity_type?` | Version history, newest first |

Version responses contain `id`, entity/version identifiers, status, effective/expiry dates, previous version, publisher and timestamps. `content` is stored in the database but is not included in this response model.

### Agent 8 — Compliance Copilot (`/api/copilot`)

| Method and path | Request parameters | Response / behavior |
|---|---|---|
| `POST /api/copilot/chat` | JSON: `question` (1–2000 chars) | `{answer, sources[], confidence_score}`. If out of scope or no qualifying evidence, answer is `No approved compliance evidence found.` |
| `POST /api/copilot/search` | JSON: `query`, optional `entity_type`, `limit` (1–20, default 6) | `{results[]}` with entity/version, regulation, clause, policy, control and retrieval confidence |

Copilot sources must be published Agent 7 versions with a linked Agent 6 review in `APPROVED`/`PUBLISHED` status, effective today and not expired. Azure OpenAI embeddings retrieve the top-K evidence; GPT-4o is prompted to use that evidence only. A keyword/intent guard rejects unrelated chat requests before generation. Citations show “Not specified in approved evidence” when a source does not contain a regulation, clause, policy or control field.

### Agent 9 — Self-Healing Repository (`/api/self-healing`)

| Method and path | Request parameters | Response / behavior |
|---|---|---|
| `POST /api/self-healing/scan` | None | Scans all registered regulatory documents against their source URLs, checks approved enterprise repository files/registers, and repairs missing published-knowledge embeddings; returns counts and resource statuses |
| `GET /api/self-healing/status` | Query: `resource_type?`, `limit` (1–1000, default 200) | Current health rows with resource/document IDs, issue type, expected/actual hashes, detection/recovery timestamps and details |
| `GET /api/self-healing/recovery-history` | Query: `document_id?`, `limit` (1–1000, default 100) | Recovery actions newest first |
| `POST /api/self-healing/restore/{document_id}` | Path: registered regulatory document ID | Validates and fetches its source, restores blob storage, records recovery, and schedules re-extraction if content/storage was changed |

Issue types include `MISSING`, `CORRUPTED`, `MODIFIED`, `SOURCE_UNAVAILABLE`, and embedding issues. Recovery status is `HEALTHY`, `RECOVERED`, `FAILED`, or `NOT_RECOVERABLE`. The scheduler runs every 1800 seconds by default (`SELF_HEALING_REPOSITORY_INTERVAL_SECONDS`). Missing policy/control-register files are detected and recorded; unlike regulatory documents, these sources do not have a source URL configured for restoration. Agent 3 re-indexes repository changes when possible. The Agent 1 watchdog continues its separate, more frequent blob-integrity scan.

## Recommended API test sequence

1. **Prepare configuration and database:** set PostgreSQL/Azure/storage settings, verify the enterprise repository path, then apply SQL migrations `001` through `007` in order.
2. **Start and check the service:** run `python run.py`; call `GET /api/health`. Confirm database, blob storage and LLM status before functional tests.
3. **Load Agent 3 reference data:** call `POST /api/mapping/ingest` so policies, controls and systems are searchable before mapping.
4. **Register a regulation:** call `POST /api/ingest` with `wait=true` and a valid source URL. Then verify `GET /api/documents` and `GET /api/documents/{doc_code}/obligations`.
5. **Verify Agents 2–5:** inspect extraction output; if not automatically run, call mapping, gap analysis and impact analysis in order. Check `GET /api/mapping/impact/{doc_code}`, `GET /api/gaps/{document_id}`, `GET /api/impact-analysis/{document_id}` and `GET /api/remediation-tasks/{document_id}`.
6. **Approve through Agent 6:** submit eligible records with `POST /api/reviews/create-bulk`; inspect pending reviews; start and approve a review. For local testing, use headers such as `X-Actor: officer-1` and `X-Actor-Role: COMPLIANCE_OFFICER`. Confirm review/audit status before proceeding.
7. **Publish through Agent 7:** create a version with `approved_review_id` set to the approved Agent 6 review, a currently effective date, and useful structured `content`/`search_text`; call publish. Confirm version and history, then search the published knowledge.
8. **Test Agent 8 last:** call `/api/copilot/search` to verify eligible evidence is indexed, then `/api/copilot/chat`. Try an unrelated or unsupported chat question and a chat question with no matching published evidence; chat should return the no-evidence message. Search with no matches should return `{results: []}`.
9. **Test Agent 9:** call `POST /api/self-healing/scan`; inspect `GET /api/self-healing/status` and `/api/self-healing/recovery-history`. To verify regulatory restoration, delete a development blob and call `POST /api/self-healing/restore/{document_id}` or wait for the background scheduler.
10. **Check operations:** inspect `GET /api/audit-logs`, Agent 6 audit verification, and `POST /api/watchdog/scan` after the end-to-end flow.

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
