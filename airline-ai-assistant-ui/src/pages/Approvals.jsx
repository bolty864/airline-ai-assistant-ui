import { useCallback, useEffect, useState } from 'react';
import { Alert, Box, Button, Card, CardActions, CardContent, Stack, TextField, Tooltip, Typography } from '@mui/material';
import { PageHeader, StatusChip, LoadState, EmptyState, displayDocumentTitle } from '../components/common.jsx';
import { useWorkspace, pendingAssets } from '../data/WorkspaceContext.jsx';
import { api } from '../services/api.js';

const OFFICER = { name: 'compliance-officer', role: 'COMPLIANCE_OFFICER' };
const ANALYST = { name: 'policy-analyst', role: 'ANALYST' };

function displayIdentity(identity) {
  if (typeof identity !== 'string' || !identity) return '—';
  return identity
    .replace(/^demo[-_]/i, '')
    .replace(/[-_]+/g, ' ')
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function canonicalIdentity(identity) {
  return typeof identity === 'string'
    ? identity.replace(/^demo[-_]/i, '').trim().toLowerCase().replace(/[-_\s]+/g, ' ')
    : '';
}

function companyKbWorkflow(detail) {
  return detail?.snapshot?.content?.workflow ?? {};
}

function defaultSecondReviewer(workflow, review) {
  if (review?.assigned_reviewer) return review.assigned_reviewer.replace(/^demo[-_]/i, '');
  return canonicalIdentity(workflow.first_approved_by) === canonicalIdentity(OFFICER.name)
    ? `${OFFICER.name}-2`
    : OFFICER.name;
}

function tomorrowDateInput() {
  const tomorrow = new Date();
  tomorrow.setDate(tomorrow.getDate() + 1);
  return new Date(tomorrow.getTime() - tomorrow.getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, 10);
}

export default function Approvals() {
  const ws = useWorkspace(['impacts']);
  const [reviews, setReviews] = useState([]);
  const [reviewError, setReviewError] = useState(null);
  const [reviewDetails, setReviewDetails] = useState({});
  const [expandedReviewId, setExpandedReviewId] = useState(null);
  const [detailLoadingId, setDetailLoadingId] = useState(null);
  const [remarks, setRemarks] = useState({});
  const [draftEdits, setDraftEdits] = useState({});
  const [reviewerIds, setReviewerIds] = useState({});
  const [busyKey, setBusyKey] = useState(null);
  const [message, setMessage] = useState(null);

  const loadReviews = useCallback(async () => {
    try {
      const result = await api.pendingReviews({ limit: 200, include_rework: true });
      setReviews(result.items ?? []);
      setReviewError(null);
    } catch (error) {
      setReviewError(error.message);
    }
  }, []);

  useEffect(() => {
    loadReviews();
  }, [loadReviews]);

  const mappingItems = pendingAssets(ws.impacts);

  const loadReviewDetail = async (reviewId) => {
    if (reviewDetails[reviewId]) return reviewDetails[reviewId];
    setDetailLoadingId(reviewId);
    try {
      const detail = await api.reviewDetail(reviewId);
      setReviewDetails((current) => ({ ...current, [reviewId]: detail }));
      const workflow = companyKbWorkflow(detail);
      if (workflow.stage === 'COMPANY_KB_FINAL_REVIEW') {
        const content = detail.snapshot?.content ?? {};
        setDraftEdits((current) => ({
          ...current,
          [reviewId]: current[reviewId] ?? {
            effective_date: detail.snapshot?.effective_date ?? '',
            policy_section: content.policy_section ?? '',
            sop_update: content.sop_update ?? '',
            control_update: content.control_update ?? '',
            action_plan_json: JSON.stringify(content.action_plan ?? [], null, 2),
            rationale: content.rationale ?? '',
          },
        }));
        setReviewerIds((current) => ({
          ...current,
          [reviewId]: current[reviewId] ?? defaultSecondReviewer(workflow, detail.review),
        }));
      }
      return detail;
    } catch (error) {
      setMessage({ severity: 'error', text: `Could not load review ${reviewId}: ${error.message}` });
      throw error;
    } finally {
      setDetailLoadingId(null);
    }
  };

  const toggleReviewDetails = async (reviewId) => {
    if (expandedReviewId === reviewId) {
      setExpandedReviewId(null);
      return;
    }
    setExpandedReviewId(reviewId);
    if (reviewDetails[reviewId]) return;
    try {
      await loadReviewDetail(reviewId);
    } catch {
      setExpandedReviewId(null);
    }
  };

  const actOnReview = async (review, action) => {
    const key = `review-${review.id}`;
    const note = (remarks[review.id] ?? '').trim();
    if (action !== 'start' && note.length < 5) {
      setMessage({ severity: 'warning', text: 'Enter at least five characters of review remarks.' });
      return;
    }

    setBusyKey(key);
    setMessage(null);
    try {
      const detail = review.entity_type === 'KNOWLEDGE_VERSION'
        ? await loadReviewDetail(review.id)
        : null;
      const workflow = companyKbWorkflow(detail);
      const isFinalKbReview = workflow.stage === 'COMPANY_KB_FINAL_REVIEW';
      const reviewerName = isFinalKbReview
        ? (reviewerIds[review.id] ?? defaultSecondReviewer(workflow, detail?.review))
        : OFFICER.name;
      if (isFinalKbReview && canonicalIdentity(reviewerName) === canonicalIdentity(workflow.first_approved_by)) {
        setMessage({ severity: 'warning', text: 'Choose a different reviewer from the first approver before continuing.' });
        return;
      }
      const actor = isFinalKbReview
        ? { name: reviewerName, role: 'COMPLIANCE_OFFICER' }
        : OFFICER;
      let result;
      if (action === 'start') result = await api.startReview(review.id, actor);
      if (action === 'approve') result = await api.approveReview(review.id, note, actor);
      if (action === 'request-changes') result = await api.requestChanges(review.id, note, actor);
      if (action === 'reject') result = await api.rejectReview(review.id, note, actor);
      const automationMessage = result?.automation_action === 'COMPANY_KB_DRAFT_QUEUED'
        ? ' First approval recorded; an editable company KB draft is awaiting a second reviewer.'
        : result?.automation_action === 'COMPANY_KB_SCHEDULED'
          ? ` Second approval recorded; the KB version is scheduled for ${result.effective_date}.`
          : '';
      setMessage({
        severity: 'success',
        text: `Review ${review.id} ${action === 'start' ? 'started' : action.replace('-', ' ')}.${automationMessage}`,
      });
      await loadReviews();
    } catch (error) {
      setMessage({ severity: 'error', text: error.message });
    } finally {
      setBusyKey(null);
    }
  };

  const updateDraftField = (reviewId, field, value) => {
    setDraftEdits((current) => ({
      ...current,
      [reviewId]: { ...current[reviewId], [field]: value },
    }));
  };

  const saveCompanyKbDraft = async (review) => {
    const edit = draftEdits[review.id];
    if (!edit) return;
    setBusyKey(`review-${review.id}`);
    setMessage(null);
    try {
      const actionPlan = JSON.parse(edit.action_plan_json || '[]');
      if (!Array.isArray(actionPlan)) throw new Error('Action plan must be a JSON array.');
      const result = await api.updateCompanyKnowledgeDraft(review.entity_id, {
        review_id: review.id,
        effective_date: edit.effective_date,
        policy_section: edit.policy_section,
        sop_update: edit.sop_update,
        control_update: edit.control_update,
        action_plan: actionPlan,
        rationale: edit.rationale,
      }, ANALYST);
      if (result.review_status === 'REWORK_REQUIRED') {
        await api.resubmitReview(review.id, 'Updated the company KB draft and resubmitted for approval.', ANALYST);
        setMessage({ severity: 'success', text: 'Draft updated and resubmitted to the independent reviewer.' });
      } else {
        setMessage({ severity: 'success', text: 'Company KB draft updated. The current approved policy remains unchanged.' });
      }
      const detail = await api.reviewDetail(review.id);
      setReviewDetails((current) => ({ ...current, [review.id]: detail }));
      await loadReviews();
    } catch (error) {
      setMessage({ severity: 'error', text: error.message });
    } finally {
      setBusyKey(null);
    }
  };

  const decideMapping = async (item, status) => {
    setBusyKey(item.key);
    setMessage(null);
    try {
      await api.reviewMapping(item.mapping_id, status);
      setMessage({ severity: 'success', text: `${item.name} marked ${status.toLowerCase()}. Audit evidence captured.` });
      ws.reload();
    } catch (error) {
      setMessage({ severity: 'error', text: error.message });
    } finally {
      setBusyKey(null);
    }
  };

  return (
    <>
      <PageHeader eyebrow="Remediation" title="Compliance review & approval" subtitle="Review pending submissions and policy-mapping proposals" />

      {message && <Alert severity={message.severity} sx={{ mb: 2 }} onClose={() => setMessage(null)}>{message.text}</Alert>}
      {reviewError && <Alert severity="error" sx={{ mb: 2 }}>Could not load compliance reviews: {reviewError}</Alert>}

      <LoadState loading={ws.loading} error={ws.error} onRetry={ws.reload}>
        <Stack spacing={3}>
          <Box>
            <Typography variant="h6" fontWeight={700} sx={{ mb: 1.5 }}>Compliance review queue</Typography>
            {reviews.length === 0 ? (
              <Card><EmptyState text="No pending reviews. Import a policy or submit an artifact from AI policy drafts." /></Card>
            ) : (
              <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', md: 'repeat(2, 1fr)' }, gap: 2 }}>
                {reviews.map((review) => {
                  const key = `review-${review.id}`;
                  const busy = busyKey === key;
                  const detail = reviewDetails[review.id];
                  const workflow = companyKbWorkflow(detail);
                  const isFinalKbReview = workflow.stage === 'COMPANY_KB_FINAL_REVIEW';
                  const draftEdit = draftEdits[review.id];
                  return (
                    <Card key={review.id}>
                      <CardContent>
                        <Stack direction="row" justifyContent="space-between" alignItems="center" mb={1}>
                          <Typography variant="subtitle1" fontWeight={700}>{displayDocumentTitle(review.title ?? `${review.entity_type} ${review.entity_id}`)}</Typography>
                          <StatusChip value={review.review_status} />
                        </Stack>
                        <Stack direction="row" spacing={2} useFlexGap flexWrap="wrap">
                          <Typography variant="caption" color="text.secondary">Type: <b>{review.entity_type}</b></Typography>
                          <Typography variant="caption" color="text.secondary">Submitted by: <b>{displayIdentity(review.submitted_by)}</b></Typography>
                          <Typography variant="caption" color="text.secondary">Priority: <b>{review.priority}</b></Typography>
                          <Typography variant="caption" color="text.secondary">Due: <b>{review.due_at ? new Date(review.due_at).toLocaleDateString() : '—'}</b></Typography>
                        </Stack>
                        {review.review_status === 'UNDER_REVIEW' && (
                          <TextField
                            label="Review remarks"
                            value={remarks[review.id] ?? ''}
                            onChange={(event) => setRemarks((current) => ({ ...current, [review.id]: event.target.value }))}
                            inputProps={{ maxLength: 4000 }}
                            multiline
                            minRows={2}
                            fullWidth
                            sx={{ mt: 2 }}
                          />
                        )}
                      </CardContent>
                      <CardActions>
                        <Button size="small" onClick={() => toggleReviewDetails(review.id)} disabled={detailLoadingId === review.id}>
                          {detailLoadingId === review.id ? 'Loading submission…' : expandedReviewId === review.id ? 'Hide submission' : 'View submission'}
                        </Button>
                        {review.review_status === 'PENDING' ? (
                          <Button variant="outlined" disabled={busy} onClick={() => actOnReview(review, 'start')}>Start review</Button>
                        ) : review.review_status === 'UNDER_REVIEW' ? (
                          <>
                            <Button variant="contained" color="success" disabled={busy || (remarks[review.id] ?? '').trim().length < 5} onClick={() => actOnReview(review, 'approve')}>Approve</Button>
                            <Button variant="outlined" disabled={busy || (remarks[review.id] ?? '').trim().length < 5} onClick={() => actOnReview(review, 'request-changes')}>Request changes</Button>
                            <Button variant="outlined" color="error" disabled={busy || (remarks[review.id] ?? '').trim().length < 5} onClick={() => actOnReview(review, 'reject')}>Reject</Button>
                          </>
                        ) : null}
                      </CardActions>
                      {expandedReviewId === review.id && reviewDetails[review.id] && (
                        <Box sx={{ px: 2, pb: 2 }}>
                          {isFinalKbReview && (
                            <Stack spacing={1.5} sx={{ mb: 2 }}>
                              <Alert severity="info">
                                This is an editable company KB draft. The existing approved document stays unchanged until this independent review is approved and its effective date arrives.
                                First approver: <b>{displayIdentity(workflow.first_approved_by)}</b>.
                              </Alert>
                              <TextField
                                label="Second reviewer identity"
                                value={reviewerIds[review.id] ?? defaultSecondReviewer(workflow, detail.review)}
                                onChange={(event) => setReviewerIds((current) => ({ ...current, [review.id]: event.target.value }))}
                                disabled={review.review_status === 'UNDER_REVIEW'}
                                helperText="Use a reviewer identity different from the first approver. These identifiers do not authenticate users."
                                fullWidth
                              />
                              <Button
                                component="a"
                                href={api.knowledgeBaseDraftDownloadUrl(review.entity_id)}
                                size="small"
                                sx={{ alignSelf: 'flex-start' }}
                              >
                                Download staged DOCX
                              </Button>
                              {draftEdit && (
                                <>
                                  <TextField
                                    label="Effective date"
                                    type="date"
                                    value={draftEdit.effective_date}
                                    onChange={(event) => updateDraftField(review.id, 'effective_date', event.target.value)}
                                    InputLabelProps={{ shrink: true }}
                                    inputProps={{ min: tomorrowDateInput() }}
                                  />
                                  <TextField
                                    label="Policy section"
                                    value={draftEdit.policy_section}
                                    onChange={(event) => updateDraftField(review.id, 'policy_section', event.target.value)}
                                    multiline
                                    minRows={3}
                                    fullWidth
                                  />
                                  <TextField
                                    label="SOP update"
                                    value={draftEdit.sop_update}
                                    onChange={(event) => updateDraftField(review.id, 'sop_update', event.target.value)}
                                    multiline
                                    minRows={2}
                                    fullWidth
                                  />
                                  <TextField
                                    label="Control update"
                                    value={draftEdit.control_update}
                                    onChange={(event) => updateDraftField(review.id, 'control_update', event.target.value)}
                                    multiline
                                    minRows={2}
                                    fullWidth
                                  />
                                  <TextField
                                    label="Action plan (JSON array)"
                                    value={draftEdit.action_plan_json}
                                    onChange={(event) => updateDraftField(review.id, 'action_plan_json', event.target.value)}
                                    multiline
                                    minRows={4}
                                    fullWidth
                                  />
                                  <TextField
                                    label="Rationale"
                                    value={draftEdit.rationale}
                                    onChange={(event) => updateDraftField(review.id, 'rationale', event.target.value)}
                                    multiline
                                    minRows={2}
                                    fullWidth
                                  />
                                  <Button
                                    variant="outlined"
                                    disabled={busy || review.review_status === 'UNDER_REVIEW'}
                                    onClick={() => saveCompanyKbDraft(review)}
                                  >
                                    {review.review_status === 'REWORK_REQUIRED' ? 'Save edits and resubmit' : 'Save draft'}
                                  </Button>
                                </>
                              )}
                            </Stack>
                          )}
                          <Typography variant="subtitle2" fontWeight={700}>Submitted snapshot</Typography>
                          <Box component="pre" sx={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', fontSize: 12, maxHeight: 320, overflow: 'auto', bgcolor: 'action.hover', p: 1.5, borderRadius: 1 }}>
                            {JSON.stringify(reviewDetails[review.id].snapshot, null, 2)}
                          </Box>
                          {reviewDetails[review.id].stale && <Alert severity="warning">This artifact changed after submission. Do not decide this snapshot; resubmit the updated artifact.</Alert>}
                        </Box>
                      )}
                    </Card>
                  );
                })}
              </Box>
            )}
          </Box>

          <Box>
            <Typography variant="h6" fontWeight={700} sx={{ mb: 1.5 }}>Proposed mapping decisions</Typography>
            {mappingItems.length === 0 ? (
              <Card><EmptyState text="No proposed policy/control mappings are waiting for review." /></Card>
            ) : (
              <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', md: 'repeat(2, 1fr)' }, gap: 2 }}>
                {mappingItems.map((item) => {
                  const canAct = item.mapping_id != null;
                  const reason = canAct ? '' : 'The mapping ID is missing from the impact response, so this cannot be reviewed yet.';
                  return (
                    <Card key={item.key}>
                      <CardContent>
                        <Stack direction="row" justifyContent="space-between" alignItems="center" mb={1}>
                          <Typography variant="subtitle1" fontWeight={700}>{item.name}</Typography>
                          <StatusChip value={item.review_status} />
                        </Stack>
                        <Typography variant="body2" mb={1}>{item.rationale || 'No rationale returned.'}</Typography>
                        <Stack direction="row" spacing={2} useFlexGap flexWrap="wrap">
                          <Typography variant="caption" color="text.secondary">Document: <b>{item.doc_code}</b></Typography>
                          <Typography variant="caption" color="text.secondary">Clause: <b>{item.clause ?? '—'}</b></Typography>
                          <Typography variant="caption" color="text.secondary">Relevance: <b>{item.relevance ?? '—'}%</b></Typography>
                          <Typography variant="caption" color="text.secondary">Link: <b>{item.link_type}</b></Typography>
                        </Stack>
                      </CardContent>
                      <CardActions>
                        <Tooltip title={reason}><span><Button size="small" variant="contained" color="success" disabled={!canAct || busyKey === item.key} onClick={() => decideMapping(item, 'CONFIRMED')}>Approve</Button></span></Tooltip>
                        <Tooltip title={reason}><span><Button size="small" variant="outlined" color="error" disabled={!canAct || busyKey === item.key} onClick={() => decideMapping(item, 'REJECTED')}>Reject</Button></span></Tooltip>
                      </CardActions>
                    </Card>
                  );
                })}
              </Box>
            )}
          </Box>
        </Stack>
      </LoadState>
    </>
  );
}
