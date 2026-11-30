# C.A.R.E airline compliance demo

## Case study in one minute

An airline compliance team must keep up with changing aviation and cyber requirements, determine which internal policies and controls are affected, and prove that identified gaps are reviewed and addressed. The manual approach spreads regulatory documents, policy files and evidence across teams; it is slow to trace and difficult to audit.

C.A.R.E turns that work into a traceable workflow. It monitors regulatory sources (Agent 1), extracts obligations (Agent 2), maps them to enterprise policies and controls (Agent 3), assesses gaps (Agent 4), drafts proposed changes (Agent 5), requires an officer review (Agent 6), governs approved versions (Agent 7), and answers questions from approved evidence with citations (Agent 8). Agents 9 and 10 add bounded personal-data discovery and repository health checks. AI assists the workflow; it does not replace the compliance officer or make a policy official without approval.

## Three-step demo

### 1. Show the problem and the evidence

Open the dashboard and **Regulations repository**. Explain that requirements arrive from different regulators and need to be tracked as source documents before anyone can act on them. Open a prepared DGCA or CERT-In document and show its source, status and extracted obligations.

**Say:** “The first challenge is not just finding a regulation; it is turning the right, current source into obligations we can trace.”

Use preloaded documents for a timed presentation. A live crawl depends on external websites and can be slow or change the demo dataset.

### 2. Trace obligations to controls and gaps

Open **Policy mapping** to show which internal policies, controls and systems support an obligation. Then open **Gap analysis** to show the coverage, risk and recommended action. Follow one obligation from source clause to mapped evidence and gap.

**Say:** “C.A.R.E links each requirement to our controls, highlights what is missing, and gives the team a prioritized starting point instead of an unstructured checklist.”

Prepare Agent 2–4 records before the demo. In the deployed environment checked for this guide, the API returned four regulatory documents but zero extracted obligations, so this part needs prepared data before it can be shown end-to-end.

### 3. Close the loop and ask the Copilot

From a prepared gap, show a proposed change in **AI policy drafts**. Walk through the Agent 6 officer review and Agent 7 publication; emphasize that a draft is not official until approved. Finally, open **AI copilot chat**, ask a question answerable from the approved CARE policy, and point to the source citation. Ask an unrelated question only if time permits, to demonstrate that the Copilot should not invent compliance evidence.

**Say:** “The result is a controlled loop: evidence informs a draft, a human approves it, the approved version becomes searchable, and the Copilot answers from that governed knowledge.”

Keep Agent 9 and Agent 10 as optional closing screens. Only run their scan buttons against explicitly authorized, disposable demo sources; Agent 10 can fetch sources or repair embeddings. Do not trigger Agent 1 delete/restore, live crawls, re-indexing, publication or data scans on a production demo account.

## Deployed-app smoke test (2026-11-30)

- The React app loaded at [https://care.centralindia.cloudapp.azure.com/](https://care.centralindia.cloudapp.azure.com/), and its API requests reached the separate `careapi.centralindia.cloudapp.azure.com` host.
- Read-only dashboard, health and Agent 9 discovery requests returned HTTP 200. The health page reported database and blob storage healthy, Azure Blob storage mode, `gpt-5-nano`, and `text-embedding-3-small`. Agent 9 showed no prior scans or findings.
- The Repository health page showed the Agent 10 scan confirmation; no scan was started because this environment uses configured Azure resources.
- One Copilot question about CARE passenger-data retention returned: “Passenger API and PNR data shall be retained for 3 years from the date of the flight, after which records must be securely purged from all production and archive stores.” The UI showed confidence 81%.
- **Citation display follow-up:** the deployed UI showed only a generic “Source” chip for that answer. The UI source-label mapping has been corrected in the workspace to display citation fields (policy, regulation, clause and control). Redeploy the React app before presenting citations as verified in the deployed UI.

The deployed health page also showed zero extracted obligations. Do not promise the full source-to-gap workflow until the demo dataset has been prepared and verified in the target environment.
