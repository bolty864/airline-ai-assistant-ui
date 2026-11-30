// Thin client for the AeroComply API. Base URL comes from VITE_API_BASE_URL.
const BASE = (import.meta.env.VITE_API_BASE_URL || 'https://careapi.centralindia.cloudapp.azure.com').replace(/\/$/, '');

export class ApiError extends Error {
  constructor(status, code, message) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

function toMessage(data, res) {
  if (typeof data?.detail === 'string') return data.detail;
  if (Array.isArray(data?.detail)) return data.detail.map((d) => d.msg).join('; ');
  if (typeof data?.detail?.detail === 'string') return data.detail.detail;
  if (typeof data?.detail?.message === 'string') return data.detail.message;
  if (typeof data?.message === 'string') return data.message;
  return res.statusText || 'Request failed';
}

async function request(path, { method = 'GET', body, headers } = {}) {
  let res;
  const isFormData = typeof FormData !== 'undefined' && body instanceof FormData;
  try {
    res = await fetch(`${BASE}${path}`, {
      method,
      headers: {
        ...(body && !isFormData ? { 'Content-Type': 'application/json' } : {}),
        ...headers,
      },
      body: body ? (isFormData ? body : JSON.stringify(body)) : undefined,
    });
  } catch {
    throw new ApiError(0, 'network_error', `Cannot reach the API at ${BASE}`);
  }

  let data = null;
  try {
    data = await res.json();
  } catch {
    // empty or non-JSON body
  }

  if (!res.ok) {
    throw new ApiError(res.status, data?.error ?? `http_${res.status}`, toMessage(data, res));
  }
  return data;
}

const DEFAULT_ACTOR = { name: 'demo-analyst', role: 'ANALYST' };

function actorHeaders(actor) {
  const a = { ...DEFAULT_ACTOR, ...actor };
  return { 'X-Actor': a.name, 'X-Actor-Role': a.role };
}

function query(params) {
  const p = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '') p.set(k, String(v));
  });
  const s = p.toString();
  return s ? `?${s}` : '';
}

export const api = {
  health: () => request('/api/health'),
  listDocuments: () => request('/api/documents'),
  documentObligations: (docCode) => request(`/api/documents/${encodeURIComponent(docCode)}/obligations`),
  extractObligations: (documentId) => request(`/api/obligations/extract/${documentId}?run_in_background=true`, { method: 'POST' }),
  extractObligationsSync: (documentId, force = false) =>
    request(`/api/obligations/extract/${documentId}${query({ force, run_in_background: false })}`, { method: 'POST' }),
  auditLogs: (limit = 100, docCode) => request(`/api/audit-logs${query({ limit, doc_code: docCode })}`),
  mappingImpact: (docCode) => request(`/api/mapping/impact/${encodeURIComponent(docCode)}`),
  repositoryAssets: () => request('/api/mapping/repository'),
  mapDocument: (docCode) => request(`/api/mapping/map/document/${encodeURIComponent(docCode)}`, { method: 'POST' }),
  ingestEnterpriseRepository: () => request('/api/mapping/ingest', { method: 'POST' }),
  analyzeGaps: (documentId, force = false) =>
    request(`/api/gaps/analyze/${documentId}${query({ force, run_in_background: false })}`, { method: 'POST' }),
  reviewMapping: (mappingId, reviewStatus) =>
    request(`/api/mapping/mappings/${mappingId}`, { method: 'PATCH', body: { review_status: reviewStatus } }),
  gaps: (documentId) => request(`/api/gaps/${documentId}`),
  generatePolicyDraft: (documentId, payload) =>
    request(`/api/policy-drafts/${documentId}`, { method: 'POST', body: payload }),
  remediationTasks: (documentId) => request(`/api/remediation-tasks/${documentId}`),
  watchdogScan: () => request('/api/watchdog/scan', { method: 'POST' }),
  simulateDelete: (docCode) => request('/api/demo/simulate-delete', { method: 'POST', body: { doc_code: docCode } }),
  ingest: (payload) => request('/api/ingest', { method: 'POST', body: payload }),
  uploadRegulatoryFile: (file, regulator, title) => {
    const body = new FormData();
    body.append('file', file);
    body.append('regulator', regulator);
    if (title?.trim()) body.append('title', title.trim());
    return request('/api/demo/upload-regulation', { method: 'POST', body });
  },
  triggerCrawl: (regulators, maxItems = 5) =>
    request('/api/crawl/trigger', { method: 'POST', body: { regulators, max_items: maxItems } }),

  // Supplemental regulatory change impact
  remediationTasksFiltered: (documentId, filters = {}) =>
    request(`/api/remediation-tasks/${documentId}${query({ ...filters })}`),

  // Agent 6 - human review workflow (X-Actor headers identify the reviewer)
  createReview: (payload, actor) => request('/api/reviews/create', { method: 'POST', body: payload, headers: actorHeaders(actor) }),
  createBulkReviews: (payload, actor) => request('/api/reviews/create-bulk', { method: 'POST', body: payload, headers: actorHeaders(actor) }),
  pendingReviews: (filters = {}) => request(`/api/reviews/pending${query(filters)}`),
  reviewStats: () => request('/api/reviews/stats'),
  listReviews: (filters = {}) => request(`/api/reviews${query(filters)}`),
  runSlaCheck: (actor) => request('/api/reviews/sla-check', { method: 'POST', headers: actorHeaders(actor) }),
  startReview: (reviewId, actor) => request(`/api/reviews/start/${reviewId}`, { method: 'POST', headers: actorHeaders(actor) }),
  approveReview: (reviewId, remarks, actor) =>
    request(`/api/reviews/approve/${reviewId}`, { method: 'POST', body: remarks ? { remarks } : null, headers: actorHeaders(actor) }),
  rejectReview: (reviewId, remarks, actor) =>
    request(`/api/reviews/reject/${reviewId}`, { method: 'POST', body: { remarks }, headers: actorHeaders(actor) }),
  requestChanges: (reviewId, remarks, actor) =>
    request(`/api/reviews/request-changes/${reviewId}`, { method: 'POST', body: { remarks }, headers: actorHeaders(actor) }),
  resubmitReview: (reviewId, remarks, actor) =>
    request(`/api/reviews/resubmit/${reviewId}`, { method: 'POST', body: remarks ? { remarks } : null, headers: actorHeaders(actor) }),
  publishReview: (reviewId, actor) => request(`/api/reviews/publish/${reviewId}`, { method: 'POST', headers: actorHeaders(actor) }),
  assignReview: (reviewId, reviewer, actor) =>
    request(`/api/reviews/assign/${reviewId}`, { method: 'POST', body: { reviewer }, headers: actorHeaders(actor) }),
  escalateReview: (reviewId, reason, escalateTo, actor) =>
    request(`/api/reviews/escalate/${reviewId}`, { method: 'POST', body: { reason, escalate_to: escalateTo ?? null }, headers: actorHeaders(actor) }),
  addComment: (reviewId, text, commentType = 'GENERAL', actor) =>
    request(`/api/reviews/comment/${reviewId}`, { method: 'POST', body: { text, comment_type: commentType }, headers: actorHeaders(actor) }),
  reviewDetail: (reviewId) => request(`/api/reviews/${reviewId}`),
  reviewAudit: (reviewId) => request(`/api/reviews/${reviewId}/audit`),
  verifyReviewAudit: (reviewId) => request(`/api/reviews/${reviewId}/audit/verify`),

  // Agent 7 - knowledge governance
  governanceSearch: (q, entityType, limit = 20) => request(`/api/governance/search${query({ q, entity_type: entityType, limit })}`),
  governancePolicies: () => request('/api/governance/policies'),
  knowledgeBaseDocument: () => request('/api/governance/knowledge-base/document'),
  knowledgeBaseDocumentDownloadUrl: () => `${BASE}/api/governance/knowledge-base/document/download`,
  knowledgeBaseDraftDownloadUrl: (versionId) =>
    `${BASE}/api/governance/knowledge-base/drafts/${versionId}/download`,
  updateCompanyKnowledgeDraft: (versionId, payload, actor) =>
    request(`/api/governance/drafts/${versionId}`, {
      method: 'PATCH',
      body: payload,
      headers: actorHeaders(actor),
    }),
  importPolicyForCopilot: (docCode, payload) =>
    request(`/api/governance/import-policy/${encodeURIComponent(docCode)}`, { method: 'POST', body: payload }),
  governanceHistory: (entityId, entityType) => request(`/api/governance/history/${entityId}${query({ entity_type: entityType })}`),
  governanceVersions: (entityId, entityType) => request(`/api/governance/version/${entityId}${query({ entity_type: entityType })}`),
  publishGovernanceVersion: (versionId, publishedBy, remarks) =>
    request('/api/governance/publish', { method: 'POST', body: { version_id: versionId, published_by: publishedBy, remarks: remarks ?? null } }),

  // Agent 8 - compliance copilot
  copilotChat: (question) => request('/api/copilot/chat', { method: 'POST', body: { question } }),
  copilotSearch: (searchQuery, entityType, limit = 10) =>
    request('/api/copilot/search', { method: 'POST', body: { query: searchQuery, entity_type: entityType ?? null, limit } }),

  // Agent 10 - repository self-healing
  selfHealingStatus: (filters = {}) => request(`/api/self-healing/status${query(filters)}`),
  selfHealingScan: () => request('/api/self-healing/scan', { method: 'POST' }),
  recoveryHistory: (documentId, limit = 100) => request(`/api/self-healing/recovery-history${query({ document_id: documentId, limit })}`),
  restoreDocument: (documentId) => request(`/api/self-healing/restore/${documentId}`, { method: 'POST' }),

  // Agent 9 - personal data discovery
  dataDiscoveryScan: (sources, sampleRows = 100) =>
    request('/api/data-discovery/scan', { method: 'POST', body: { sources, sample_rows: sampleRows } }),
  dataDiscoveryReports: (limit = 100) => request(`/api/data-discovery/reports${query({ limit })}`),
  dataDiscoveryFindings: (filters = {}) => request(`/api/data-discovery/findings${query(filters)}`),
  dataDiscoveryDashboard: () => request('/api/data-discovery/dashboard'),
};
