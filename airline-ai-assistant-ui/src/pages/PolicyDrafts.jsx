import { useEffect, useMemo, useState } from 'react';
import { Alert, Box, Button, Card, CardContent, Divider, MenuItem, Stack, TextField, Typography } from '@mui/material';
import { PageHeader, Panel, LoadState, EmptyState, StatusChip, displayDocumentTitle } from '../components/common.jsx';
import { useWorkspace } from '../data/WorkspaceContext.jsx';
import { api } from '../services/api.js';

const ANALYST = { name: 'compliance-analyst', role: 'ANALYST' };
const OFFICER = { name: 'compliance-officer', role: 'COMPLIANCE_OFFICER' };

function isGap(gap) {
  const type = (gap?.gap_type ?? '').trim().toLowerCase();
  return gap && type !== 'no gap' && type !== 'compliant';
}

function getPolicyDocCode(policy) {
  return policy.code?.split('#')[0] ?? '';
}

function contentLines(content) {
  if (!content) return [];
  return [
    ['Policy update', content.policy_section],
    ['SOP update', content.sop_update],
    ['Control update', content.control_update],
    ['Rationale', content.rationale],
  ].filter(([, text]) => text);
}

export default function PolicyDrafts() {
  const ws = useWorkspace(['documents', 'obligations', 'gaps', 'impacts']);
  const [policies, setPolicies] = useState([]);
  const [policyError, setPolicyError] = useState(null);
  const [importPolicyCode, setImportPolicyCode] = useState('');
  const [draftPolicyCode, setDraftPolicyCode] = useState('');
  const [obligationKey, setObligationKey] = useState('');
  const [effectiveDate, setEffectiveDate] = useState(new Date().toISOString().slice(0, 10));
  const [artifact, setArtifact] = useState(null);
  const [review, setReview] = useState(null);
  const [reviewStatus, setReviewStatus] = useState(null);
  const [remarks, setRemarks] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(null);

  const companyPolicies = useMemo(
    () => policies.filter((policy) => !/demo only/i.test(policy.title ?? '')),
    [policies],
  );

  useEffect(() => {
    let active = true;
    api.governancePolicies().then((items) => {
      if (active) {
        setPolicies(items);
        const firstCompanyPolicy = items.find((policy) => !/demo only/i.test(policy.title ?? ''));
        setImportPolicyCode((current) => current || firstCompanyPolicy?.doc_code || '');
      }
    }).catch((error) => {
      if (active) setPolicyError(error.message);
    });
    return () => { active = false; };
  }, []);

  const draftableObligations = useMemo(() => ws.obligations.flatMap((obligation) => {
    const document = ws.documents.find((item) => item.doc_code === obligation.doc_code);
    const gap = ws.gaps.find((item) => item.obligation_id === obligation.id && isGap(item));
    const impact = ws.impacts.find((item) => item.doc_code === obligation.doc_code
      && item.obligation_id === obligation.id);
    const mappedPolicies = (impact?.policies ?? []).filter((policy) => getPolicyDocCode(policy));
    if (!document || !gap || (mappedPolicies.length === 0 && companyPolicies.length === 0)) return [];
    return [{ obligation, document, gap, impact, mappedPolicies }];
  }), [ws.obligations, ws.documents, ws.gaps, ws.impacts, companyPolicies]);

  const selected = draftableObligations.find(
    (item) => `${item.document.id}:${item.obligation.id}` === obligationKey,
  ) ?? draftableObligations[0];
  const creatingNewSection = Boolean(selected && selected.mappedPolicies.length === 0);

  const resetReview = () => {
    setReview(null);
    setReviewStatus(null);
    setRemarks('');
  };

  const generateDraft = async () => {
    if (!selected) return;
    setBusy(true);
    setMessage(null);
    resetReview();
    try {
      const selectedPolicy = draftPolicyCode
        || (creatingNewSection ? companyPolicies[0]?.doc_code : getPolicyDocCode(selected.mappedPolicies[0]));
      const result = await api.generatePolicyDraft(selected.document.id, {
        obligation_id: selected.obligation.id,
        effective_date: effectiveDate,
        ...(selectedPolicy ? { policy_doc_code: selectedPolicy } : {}),
        ...(creatingNewSection ? { new_policy_section: true } : {}),
      });
      setArtifact(result);
      try {
        const reviewResult = await api.createReview({
          entity_type: 'KNOWLEDGE_VERSION',
          entity_id: result.version_id,
          notes: `Review policy draft ${result.version} for ${result.policy_doc_code}.`,
        }, ANALYST);
        setReview(reviewResult);
        setReviewStatus(reviewResult.review_status);
        setMessage({
          severity: 'success',
          text: `Draft ${result.version} was created and queued for compliance review (${reviewResult.review_status}).`,
        });
      } catch (error) {
        setMessage({
          severity: 'warning',
          text: `Draft ${result.version} was created, but review submission failed: ${error.message}. Submit it for compliance review from this page.`,
        });
      }
    } catch (error) {
      setMessage({ severity: 'error', text: error.message });
    } finally {
      setBusy(false);
    }
  };

  const importPolicy = async () => {
    if (!importPolicyCode) return;
    setBusy(true);
    setMessage(null);
    resetReview();
    try {
      const result = await api.importPolicyForCopilot(importPolicyCode, { effective_date: effectiveDate });
      const importedArtifact = {
        version_id: result.version.id,
        version: result.version.version_number,
        version_status: result.version.version_status,
        policy_doc_code: result.source_doc_code,
        policy_title: result.content.policy_title,
        effective_date: result.version.effective_date,
        content: result.content,
        sources: [{ policy_doc_code: result.source_doc_code, sections: result.section_count }],
      };
      setArtifact(importedArtifact);
      if (['PUBLISHED', 'APPROVED'].includes(result.version.version_status)) {
        setMessage({
          severity: 'info',
          text: `This policy version is already ${result.version.version_status.toLowerCase()} in the knowledge workflow.`,
        });
        return;
      }

      const existing = (await api.pendingReviews({ entity_type: 'KNOWLEDGE_VERSION', limit: 200 }))
        .items.find((item) => item.entity_id === result.version.id);
      const reviewResult = existing ?? await api.createReview({
        entity_type: 'KNOWLEDGE_VERSION',
        entity_id: result.version.id,
        notes: `Review imported policy version ${result.version.version_number}.`,
      }, ANALYST);
      setReview(reviewResult);
      setReviewStatus(reviewResult.review_status);
      setMessage({
        severity: 'success',
        text: `Policy version ${result.version.version_number} is queued for compliance review (${reviewResult.review_status}).`,
      });
    } catch (error) {
      setMessage({
        severity: 'error',
        text: `Policy import/review failed: ${error.message}. If the policy draft was created, it remains a draft and can be submitted from this page.`,
      });
    } finally {
      setBusy(false);
    }
  };

  const submitForReview = async () => {
    if (!artifact) return;
    setBusy(true);
    setMessage(null);
    try {
      const result = await api.createReview({
        entity_type: 'KNOWLEDGE_VERSION',
        entity_id: artifact.version_id,
        notes: `Review policy knowledge version ${artifact.version}.`,
      }, ANALYST);
      setReview(result);
      setReviewStatus(result.review_status);
      setMessage({ severity: 'success', text: `Submitted as review ${result.id}.` });
    } catch (error) {
      setMessage({ severity: 'error', text: error.message });
    } finally {
      setBusy(false);
    }
  };

  const startReview = async () => {
    if (!review) return;
    setBusy(true);
    setMessage(null);
    try {
      const result = await api.startReview(review.id, OFFICER);
      setReviewStatus(result.review_status);
      setMessage({ severity: 'info', text: 'Review started. Verify the policy and citations before approving.' });
    } catch (error) {
      setMessage({ severity: 'error', text: error.message });
    } finally {
      setBusy(false);
    }
  };

  const approveDraft = async () => {
    if (!review || remarks.trim().length < 5) {
      setMessage({ severity: 'warning', text: 'Enter at least five characters of approval remarks.' });
      return;
    }
    setBusy(true);
    setMessage(null);
    try {
      const result = await api.approveReview(review.id, remarks.trim(), OFFICER);
      setReviewStatus(result.review_status);
      setMessage({
        severity: 'success',
        text: result.automation_action === 'COMPANY_KB_DRAFT_QUEUED'
          ? `First approval recorded. Editable company KB version ${result.next_version_id} is awaiting a second reviewer in Approvals.`
          : 'Compliance review approval recorded.',
      });
    } catch (error) {
      setMessage({ severity: 'error', text: error.message });
    } finally {
      setBusy(false);
    }
  };

  const publishApproved = async () => {
    if (!artifact || reviewStatus !== 'APPROVED') return;
    setBusy(true);
    setMessage(null);
    try {
      const published = await api.publishGovernanceVersion(
        artifact.version_id,
        OFFICER.name,
        remarks.trim(),
      );
      setArtifact((current) => ({ ...current, version_status: published.version_status }));
      setMessage({
        severity: published.version_status === 'PUBLISHED' ? 'success' : 'info',
        text: published.version_status === 'PUBLISHED'
          ? 'Published. The approved knowledge-base DOCX was replaced and re-indexing was queued.'
          : 'Approved and scheduled. The approved knowledge-base DOCX will be replaced on its effective date.',
      });
    } catch (error) {
      setMessage({ severity: 'error', text: error.message });
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PageHeader
        eyebrow="Policy lifecycle"
        title="Policy drafting & knowledge approval"
        subtitle="Import a company policy for Copilot, or draft an update from an assessed regulatory gap."
      />

      <Alert severity="warning" sx={{ mb: 2 }}>
        Reviewer identities are placeholders and are not authenticated. Published knowledge is made available to Copilot;
        only import company-approved content in production.
      </Alert>
      {message && <Alert severity={message.severity} sx={{ mb: 2 }}>{message.text}</Alert>}
      {policyError && <Alert severity="error" sx={{ mb: 2 }}>Could not load indexed policies: {policyError}</Alert>}

      <LoadState loading={ws.loading} error={ws.error} onRetry={ws.reload}>
        <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', lg: '1fr 1fr' }, gap: 2, mb: 2 }}>
          <Panel title="Import an indexed company policy into Copilot knowledge">
            <Stack spacing={2}>
              {companyPolicies.length === 0 ? (
                <EmptyState text="No company-approved policy is available for import. Add one to the enterprise repository and refresh the indexed knowledge." />
              ) : (
                <>
                  <TextField select label="Indexed policy" value={importPolicyCode} onChange={(event) => setImportPolicyCode(event.target.value)} fullWidth>
                    {companyPolicies.map((policy) => (
                      <MenuItem key={policy.doc_code} value={policy.doc_code}>
                        {displayDocumentTitle(policy.title)} ({policy.version_tag ?? 'unversioned'} · {policy.section_count} sections)
                      </MenuItem>
                    ))}
                  </TextField>
                  <TextField
                    label="Effective date"
                    type="date"
                    value={effectiveDate}
                    onChange={(event) => setEffectiveDate(event.target.value)}
                    InputLabelProps={{ shrink: true }}
                  />
                  <Button variant="outlined" disabled={busy || !importPolicyCode || !effectiveDate} onClick={importPolicy}>
                    Import policy for review
                  </Button>
                </>
              )}
            </Stack>
          </Panel>

          <Panel title="Draft an update from a regulatory gap">
            <Stack spacing={2}>
              {draftableObligations.length === 0 ? (
                <EmptyState text="No mapped obligations with an assessed gap yet. Run regulatory monitoring, obligation extraction, policy mapping, and gap analysis first." />
              ) : (
                <>
                  <TextField
                    select
                    label="Obligation and gap"
                    value={selected ? `${selected.document.id}:${selected.obligation.id}` : ''}
                    onChange={(event) => {
                      setObligationKey(event.target.value);
                      setDraftPolicyCode('');
                    }}
                    fullWidth
                  >
                    {draftableObligations.map(({ obligation, document, gap }) => (
                      <MenuItem key={`${document.id}:${obligation.id}`} value={`${document.id}:${obligation.id}`}>
                        {document.doc_code} · {obligation.clause_ref ?? 'Clause n/a'} · {gap.gap_type}
                      </MenuItem>
                    ))}
                  </TextField>
                  {selected && (
                    <>
                      <Typography variant="body2">{selected.obligation.obligation_text}</Typography>
                      <Typography variant="caption" color="text.secondary">
                        Gap: {selected.gap.gap_type} · risk {selected.gap.risk_rating} · coverage {selected.gap.coverage_score}%
                      </Typography>
                      {creatingNewSection ? (
                        <>
                          <Alert severity="info">
                            No existing policy section is mapped to this obligation. This will propose a new section
                            in the selected company policy and submit it for human review; it will not become effective.
                          </Alert>
                          <TextField
                            select
                            label="Company policy for the new section"
                            value={draftPolicyCode || companyPolicies[0]?.doc_code || ''}
                            onChange={(event) => setDraftPolicyCode(event.target.value)}
                            fullWidth
                          >
                            {companyPolicies.map((policy) => (
                              <MenuItem key={policy.doc_code} value={policy.doc_code}>{displayDocumentTitle(policy.title)}</MenuItem>
                            ))}
                          </TextField>
                        </>
                      ) : (
                        <TextField
                          select
                          label="Mapped policy"
                          value={draftPolicyCode || getPolicyDocCode(selected.mappedPolicies[0])}
                          onChange={(event) => setDraftPolicyCode(event.target.value)}
                          fullWidth
                        >
                          {[...new Set(selected.mappedPolicies.map(getPolicyDocCode))].map((code) => (
                            <MenuItem key={code} value={code}>{code}</MenuItem>
                          ))}
                        </TextField>
                      )}
                      <Button
                        variant="contained"
                        disabled={busy || !effectiveDate || (creatingNewSection && !draftPolicyCode && !companyPolicies[0])}
                        onClick={generateDraft}
                      >
                        {creatingNewSection ? 'Generate new policy section draft' : 'Generate policy / SOP / control draft'}
                      </Button>
                    </>
                  )}
                </>
              )}
            </Stack>
          </Panel>
        </Box>

        {artifact && (
          <Card sx={{ mb: 2 }}>
            <CardContent>
              <Stack direction={{ xs: 'column', sm: 'row' }} justifyContent="space-between" alignItems="flex-start" spacing={1}>
                <Box>
                  <Typography variant="h6" fontWeight={700}>{displayDocumentTitle(artifact.policy_title)}</Typography>
                  <Typography variant="body2" color="text.secondary">
                    {artifact.policy_doc_code} · {artifact.version} · effective {artifact.effective_date}
                  </Typography>
                </Box>
                <StatusChip value={artifact.version_status} />
              </Stack>
              <Divider sx={{ my: 2 }} />
              <Stack spacing={2}>
                {artifact.content.new_policy_section && (
                  <Alert severity="warning">
                    This is a proposed new policy section, not an existing approved mapping. Verify the legal
                    interpretation and wording during review.
                  </Alert>
                )}
                {contentLines(artifact.content).map(([label, text]) => (
                  <Box key={label}>
                    <Typography variant="subtitle2" fontWeight={700}>{label}</Typography>
                    <Typography variant="body2" sx={{ whiteSpace: 'pre-wrap' }}>{text}</Typography>
                  </Box>
                ))}
                {artifact.content.sections?.map((section, index) => (
                  <Box key={`${section.section_ref}-${index}`}>
                    <Typography variant="subtitle2" fontWeight={700}>
                      {section.section_ref ? `${section.section_ref} ` : ''}{section.heading}
                    </Typography>
                    <Typography variant="body2" sx={{ whiteSpace: 'pre-wrap' }}>{section.text}</Typography>
                  </Box>
                ))}
                {artifact.content.action_plan?.length > 0 && (
                  <Box>
                    <Typography variant="subtitle2" fontWeight={700}>Action plan</Typography>
                    {artifact.content.action_plan.map((item, index) => (
                      <Typography key={`${item.task}-${index}`} variant="body2">
                        • {item.task} — {item.owner || 'Owner to be assigned'}; evidence: {item.evidence || 'not specified'}
                      </Typography>
                    ))}
                  </Box>
                )}
              </Stack>

              {artifact.sources?.length > 0 && (
                <Alert severity="info" sx={{ mt: 2 }}>
                  Source: {artifact.sources.map((source) => (
                    `${source.document ?? source.policy_doc_code ?? 'policy'}${source.clause_ref ? ` § ${source.clause_ref}` : ''}`
                  )).join('; ')}
                </Alert>
              )}

              <Divider sx={{ my: 2 }} />
              {artifact.content.knowledge_base_document && (
                <Alert severity="info" sx={{ mb: 2 }}>
                  The approved company DOCX remains unchanged until knowledge publishing releases this reviewed draft.
                  <Button
                    component="a"
                    href={api.knowledgeBaseDraftDownloadUrl(artifact.version_id)}
                    size="small"
                    sx={{ ml: 1 }}
                  >
                    Download {artifact.content.knowledge_base_document.draft_blob_path.split('/').pop()}
                  </Button>
                </Alert>
              )}
              {!review ? (
                <Button variant="outlined" disabled={busy} onClick={submitForReview}>Submit for compliance review</Button>
              ) : (
                <Stack spacing={1.5}>
                  <Typography variant="body2">
                    Review {review.id}: <StatusChip value={reviewStatus} />
                  </Typography>
                  {reviewStatus === 'PENDING' && (
                    <Button variant="outlined" disabled={busy} onClick={startReview}>Start officer review</Button>
                  )}
                  {reviewStatus === 'UNDER_REVIEW' && (
                    <>
                      <TextField
                        label="Approval remarks"
                        value={remarks}
                        onChange={(event) => setRemarks(event.target.value)}
                        inputProps={{ maxLength: 4000 }}
                        multiline
                        minRows={2}
                      />
                      <Button variant="contained" color="success" disabled={busy || remarks.trim().length < 5} onClick={approveDraft}>
                        Approve draft
                      </Button>
                    </>
                  )}
                  {reviewStatus === 'APPROVED' && artifact?.content?.workflow?.stage !== 'AGENT5_POLICY_DRAFT' && (
                    <Button variant="contained" disabled={busy} onClick={publishApproved}>
                      Publish approved version to Copilot knowledge
                    </Button>
                  )}
                </Stack>
              )}
            </CardContent>
          </Card>
        )}
      </LoadState>
    </>
  );
}
