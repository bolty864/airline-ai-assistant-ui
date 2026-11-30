# C.A.R.E Agent Usage Guide

This guide explains when to use each agent, what it needs, and what it produces. The agents support a controlled compliance workflow; their results are evidence for the compliance team, not a substitute for legal review.

## Workflow at a glance

```text
Regulatory source -> obligations -> policy/control mapping -> gap assessment
                  -> policy draft -> human review -> governed publication -> Copilot

Personal-data discovery and repository health are separate, explicitly triggered checks.
```

## Agents 1–10

| Agent | Use it when… | What it needs | Output |
|---|---|---|---|
| **1 — Regulatory Monitoring** | Register or refresh a regulation from an official source. | Document code, regulator, title, filename, reachable source URL, and working database/blob storage. | Registered/versioned document, blob, hash and audit event; optionally starts Agents 2–3. |
| **2 — Obligation Extraction** | Turn a registered regulation into traceable requirements. | Agent 1 document ID; readable PDF text layer, DOCX, or HTML; configured chat and embedding deployments. Scanned PDFs need OCR before ingestion. | Candidate clauses, extracted obligations with citations/severity/confidence, usage, warnings and failures. |
| **3 — Policy & Control Mapping** | Find internal assets that address extracted obligations. | Agent 2 obligations **and** an indexed internal repository containing relevant policies, controls and systems. Ingest/re-index it with `POST /api/mapping/ingest`. | Per-obligation policy sections, controls and systems with relevance/rationale, or an `UNMAPPED` result. |
| **4 — Gap Assessment** | Assess how well existing assets meet an obligation. | Agent 2 obligations, Agent 3 mapping completed, and registered control evidence. | Coverage, risk, gap type, observation, recommendation and `needs_review` flag. |
| **5 — Policy Drafting** | Propose a policy/SOP/control change for an assessed gap. | An obligation mapped to an active policy, a non-compliant Agent 4 gap, and an effective date. | AI-generated draft and staged DOCX, saved as a **DRAFT** Agent 7 knowledge version with sources. It is not official. |
| **6 — Compliance Officer Review** | Put generated obligations, gaps, mappings or knowledge versions before a person. | A reviewable draft artifact and reviewer identity/role. | Pending review, reviewer assignment, snapshot, decision/comments and audit trail. A person must decide. |
| **7 — Knowledge Governance** | Version and publish policy knowledge, or manage its history. | A knowledge version; Agent 6 approval is required before publication. Use effective/expiry dates where applicable. | Draft/approved/published versions, publication history, archive or rollback. Publishing updates governed knowledge and triggers indexing. |
| **8 — Compliance Copilot** | Answer compliance questions from approved, current knowledge. | Agent 7 knowledge that is published, effective, not expired, and indexed. | Evidence-grounded answer/search results with citations and confidence, or a no-approved-evidence response. |
| **9 — Personal Data Discovery** | Inspect authorized data sources for possible personal-data fields. | Explicitly selected PostgreSQL/files/blob sources, bounded sample size, and authorization to inspect them. | Scan ID/report, findings, classifications and risk summaries; the scan is bounded and does not return sampled values as findings. |
| **10 — Repository Health** | Check source files, repository resources and published-knowledge embeddings for issues. | Registered source records and access to configured storage/repository services. | Health findings and recovery history. Scans may fetch sources, restore blobs or repair embeddings; use only with authorization. |

### Main API entry points

- Agent 1: `POST /api/ingest`, `GET /api/documents`
- Agent 2: `POST /api/obligations/extract/{document_id}`
- Agent 3: `POST /api/mapping/ingest`, `POST /api/mapping/map/document/{doc_code}`, `GET /api/mapping/impact/{doc_code}`
- Agent 4: `POST /api/gaps/analyze/{document_id}`, `GET /api/gaps/{document_id}`
- Agent 5: `POST /api/policy-drafts/{document_id}`
- Agent 6: `POST /api/reviews/create` or `/api/reviews/create-bulk`, `GET /api/reviews/pending`
- Agent 7: `POST /api/governance/publish` (only after the approval gate)
- Agent 8: `POST /api/copilot/chat` or `/api/copilot/search`
- Agent 9: `POST /api/data-discovery/scan`
- Agent 10: `POST /api/self-healing/scan`

Regulatory change impact/remediation (`/api/impact-analysis/{document_id}`) is a supplemental workflow; it is separate from Agent 5 policy drafting.

## Why Policy Mapping can show only a regulation

The Policy Mapping page has four table columns: **Regulation**, **Policy**, **System**, and **Control**. The UI fills the last three from Agent 3's `/api/mapping/impact/{doc_code}` response. If Agent 3 has no relevant matches, those lists are empty and the cells render as `—`; the regulation remains visible because it comes from the obligation.

For the newly ingested Bharatiya Vayuyan Adhiniyam, 2024, the deployed API returned four obligations, all with `mapping_status: UNMAPPED` and empty policy, system, and control lists. Agent 3 compares obligations with the airline's internal repository; a regulation by itself does not provide those internal assets. To get useful mappings:

1. Make sure the configured enterprise repository contains the applicable company policies and control/system registers—not just regulatory PDFs.
2. Index that repository with `POST /api/mapping/ingest`.
3. Run Agent 3 for the document and verify its results through `GET /api/mapping/impact/{doc_code}`.
4. If the repository has no genuinely relevant asset, keep the result unmapped and create/approve an internal policy or control through the normal workflow. Do not invent a mapping just to fill the table.

If the **column headings themselves** are missing (rather than the cells showing `—`), that differs from the current workspace code, which defines all four columns. Check the table's horizontal scrollbar on narrow screens and confirm the deployed frontend has the current build.

## Demo repository documents

The backend includes a clearly labeled sample policy, a sample compliance-review SOP, and matching demo control/system registers under `backend/sample_data/enterprise/`. They are fictional test content, not approved CARE Airlines procedures or evidence of real compliance. In a local demo environment, point `ENTERPRISE_LOCAL_PATH` at that directory and run `POST /api/mapping/ingest`. The Knowledge Hub then lists the indexed policy, SOP, controls and systems. Importing the sample policy creates a draft and queues it for Agent 6; an authorized reviewer must still approve it, and Agent 7 publication is required before Copilot can use it.

## Recent run: Bharatiya Vayuyan Adhiniyam, 2024

This example shows how an unmapped obligation affects downstream agents:

- **Agent 2:** 26 candidate clauses; 4 obligations extracted; 3 clause calls failed JSON parsing, so extraction status was `PARTIAL`.
- **Agent 3:** all four obligations were `UNMAPPED`; no policies, controls, or systems were returned.
- **Agent 4:** assessed four gaps. Each was labeled `Missing Control` / `CRITICAL` and marked `needs_review`. These are provisional AI assessments, not a final legal conclusion.
- **Agent 5:** did not draft because the obligation was not mapped to an active policy (`mapping_pending`).
- **Agent 6:** eight reviews (four obligations and four gaps) were created as `PENDING`; they remain unassigned for human review.
- **Agent 7:** no knowledge version was created or published because there was no policy draft.

The next useful step is to index or add the relevant airline policy/control assets, then rerun Agent 3. Reassess the gaps after mapping; only draft a policy change if a real policy gap remains. Keep Agent 6 reviews pending until an authorized reviewer acts.

## Guardrails

- Verify the regulation source and extracted citations before treating obligations as authoritative.
- Treat `UNMAPPED` as missing internal evidence, not proof that the airline has no control.
- Treat Agent 4 risk/gap labels as reviewable assessments, especially when mappings or evidence are missing.
- Keep Agent 5 output in draft until a human approves it through Agent 6 and Agent 7 publishes it.
- Only Agent 8 answers from eligible published knowledge; drafts and unapproved versions are not Copilot evidence.
- Run Agents 9 and 10 only against authorized sources. They can inspect data or make repository repairs.
