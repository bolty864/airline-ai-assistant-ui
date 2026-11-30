# C.A.R.E Agent Usage and User Workflow Guide

This guide explains how to use the live C.A.R.E interface to turn a regulatory document into reviewed, versioned company knowledge that the Copilot can answer from. It also describes each agent's purpose, inputs and outputs. AI results support the compliance team; they are not a substitute for legal review.

Live application: [C.A.R.E](https://care.centralindia.cloudapp.azure.com/).

## Workflow at a glance

```text
Regulatory source -> obligations -> policy/control mapping -> gap assessment
                  -> policy draft -> human review -> governed publication -> Copilot

Personal-data discovery and repository health are separate, explicitly triggered checks.
```

## User steps to produce an approved Copilot answer

### Before starting

1. Use a regulatory source and company policy content that your organization is authorized to process.
2. Confirm that the company policy, SOP, control and system repository is indexed. The live Knowledge Hub displays these resources and version history; ask the platform administrator to add or index missing company-approved material.
3. Use a text-readable PDF, DOCX or HTML file. A scanned PDF may need OCR before upload.
4. Treat reviewer names shown in the UI as identifiers, not authentication. An authorized human must perform each review.

### 1. Register and analyze a regulation

Open **Regulatory workflow** and choose one of the two workflows:

- **Upload a new document:** choose a PDF, DOCX or HTML file, enter its regulator, optionally add a title, then select **Upload and run**. The workflow stores the document and runs obligation extraction, policy mapping and gap analysis in sequence. Keep the original file: a manually uploaded file has no official regulator URL for automatic restoration.
- **Run the live workflow:** select **Run live workflow** to use an official CERT-In document and the company policy repository. This workflow checks the company knowledge-base document, finds or attempts to crawl an official CERT-In document, indexes the company repository, then extracts obligations, maps them, and assesses gaps. If a valid mapped gap is found, it can also create a policy draft and submit it for review.

The upload workflow stops after gap analysis. It does **not** automatically draft, approve or publish a policy. Policy drafting and publication are separate steps below.

### 2. Verify the analysis

1. In **Regulations repository**, confirm the source document, regulator, version and processing status.
2. In **Obligations**, inspect each extracted requirement and its source clause/citation. Confirm that the quoted evidence actually supports the obligation.
3. In **Policy mapping**, check the policy, system and control associated with each obligation. An empty mapping or `UNMAPPED` result means the system found no matching indexed internal asset; it is not proof that no control exists.
4. In **Gap analysis**, compare the required state with the current policy/control evidence and review the coverage, risk, observation and recommendation.

If there is no gap, no policy draft is needed. If the obligation is unmapped, add or index relevant company-approved policy/control evidence and rerun mapping before drafting, unless the draft screen explicitly offers a new-section option for the selected company policy.

### 3. Create or import a policy version

Open **AI policy drafts**:

- To put an indexed company policy into the governance workflow, choose it under **Import an indexed company policy into Copilot knowledge**, set its effective date and select **Import policy for review**.
- To propose a change arising from a regulatory finding, choose the obligation and assessed gap under **Draft an update from a regulatory gap**. Review the obligation and gap text, select the mapped company policy (or select a company policy for a proposed new section when offered), choose the effective date, and generate the draft.

Review the generated content, rationale, source references and action plan. A generated draft is not official company policy and is not yet available to the Copilot. The workflow normally queues the first compliance review automatically. If submission did not complete, use the page's **Submit for compliance review** action.

### 4. Complete the first human review

1. Open **Approvals** and locate the pending policy/knowledge review.
2. Open **View submission** and inspect the draft, its citations and the affected policy content.
3. Select **Start review** if the item is still pending.
4. Enter review remarks, then choose **Approve**, **Request changes** or **Reject**. Approval remarks must contain at least five characters.

For a policy-draft update, the first approval creates an editable company knowledge-base draft and a second review. The first approval alone does not publish the change.

### 5. Review and approve the company knowledge-base draft

1. In **Approvals**, open the new company knowledge-base review. Confirm it is a separate review and use a different reviewer identity from the first approver.
2. Inspect the staged DOCX and proposed policy section. Download the staged DOCX if needed; edit the available draft fields and effective date where required.
3. Start the review, enter remarks, and approve or request changes/reject.
4. After the second approval, the new version is scheduled for its effective date. At that date the new version becomes current and the previous document is retained in version history/archive. Do not treat a scheduled version as effective early.

For an imported knowledge version, the page may instead show **Publish approved version to Copilot knowledge** after approval. Use that action when it is offered, then confirm the resulting status is published or scheduled.

### 6. Confirm the published result

1. Open **Policies, SOPs & controls** (Knowledge Hub).
2. Check **Company policy DOCX** and **Version history** for the new version, status and effective date.
3. Confirm the version is published and effective before using it as current guidance.
4. Open **AI copilot chat** and ask a specific question answerable from that policy. Check the answer's citations and source/version. The Copilot is intended to answer from approved, published knowledge; drafts and unapproved versions are not evidence.

**Required outcome:** a traceable regulatory document and obligations, reviewed mappings and gap assessment, a policy version approved by the required reviewers, a published/effective company knowledge version, and a Copilot response citing eligible evidence. Keep the audit trail as the record of the workflow.

### Optional operations checks

- **Personal data discovery:** select only authorized, backend-configured sources; choose a bounded sample size (1–5,000 rows), confirm the environment is disposable or approved, then run the scan. Results describe field metadata, classifications and counts rather than returning sampled values. This is not part of the regulatory-to-policy workflow.
- **Repository health:** use only when authorized for the connected environment. The integrity scan may re-index content or rebuild published knowledge embeddings. The watchdog restore test removes a stored development file copy before restoring it; do not run it against production data without explicit authorization.

**Live environment note (30 November 2026):** the Personal Data Discovery page's report and dashboard requests were blocked by the browser's CORS policy between the UI and API hosts during inspection. If that continues, ask the platform administrator to correct the API CORS configuration; it is not a user-side workflow step.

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
