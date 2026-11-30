import { useState } from 'react';
import { Alert, Box, Button, Chip, LinearProgress, Stack, TextField, Typography } from '@mui/material';
import { useNavigate } from 'react-router-dom';
import { PageHeader, KpiCard, Panel, StatusChip, LoadState, displayDocumentTitle } from '../components/common.jsx';
import { pendingAssets, useWorkspace } from '../data/WorkspaceContext.jsx';
import { api } from '../services/api.js';

const STEPS = [
  'Verify company knowledge base',
  'Select an official CERT-In document',
  'Index company policies',
  'Extract obligations',
  'Map obligations to policies and controls',
  'Run gap analysis',
  'Save a policy draft',
];

const UPLOAD_STEPS = [
  'Regulatory monitoring: store file',
  'Obligation extraction',
  'Policy mapping',
  'Gap analysis',
];

function isOfficialCertIn(document) {
  if ((document.regulator ?? '').toUpperCase() !== 'CERT-IN') return false;
  try {
    const host = new URL(document.source_url).hostname.toLowerCase();
    return host === 'cert-in.org.in' || host.endsWith('.cert-in.org.in');
  } catch {
    return false;
  }
}

function localDate() {
  const now = new Date();
  const month = String(now.getMonth() + 1).padStart(2, '0');
  const day = String(now.getDate()).padStart(2, '0');
  return `${now.getFullYear()}-${month}-${day}`;
}

export default function RegulatoryWorkflow() {
  const ws = useWorkspace(['documents', 'health', 'obligations', 'gaps', 'impacts']);
  const navigate = useNavigate();
  const h = ws.health;
  const criticalGaps = ws.gaps.filter((g) => ['HIGH', 'CRITICAL'].includes(g.risk_rating) && g.gap_type !== 'No Gap').length;
  const published = ws.documents.filter((d) => /publish/i.test(d.status ?? '')).length;
  const pending = pendingAssets(ws.impacts).length;

  const workflow = [
    `${ws.documents.length} regulations`,
    `${ws.obligations.length} obligations`,
    `${ws.impacts.length} mapped`,
    `${criticalGaps} high gaps`,
    `${pending} awaiting approval`,
    `${published} published`,
  ];

  const [running, setRunning] = useState(false);
  const [step, setStep] = useState(0);
  const [phase, setPhase] = useState('');
  const [message, setMessage] = useState(null);
  const [summary, setSummary] = useState(null);
  const [uploadFile, setUploadFile] = useState(null);
  const [uploadRegulator, setUploadRegulator] = useState('DGCA');
  const [uploadTitle, setUploadTitle] = useState('');
  const [uploadRunning, setUploadRunning] = useState(false);
  const [uploadStep, setUploadStep] = useState(0);
  const [uploadPhase, setUploadPhase] = useState('');
  const [uploadMessage, setUploadMessage] = useState(null);
  const [uploadSummary, setUploadSummary] = useState(null);

  const runLiveWorkflow = async () => {
    setUploadMessage(null);
    setRunning(true);
    setStep(0);
    setPhase('');
    setMessage(null);
    setSummary(null);
    let targetDocument = null;
    let repositoryError = null;
    let obligationsCount = 0;
    let mappedCount = 0;
    let gapsCount = 0;

    const startStep = (index) => {
      setStep(index);
      setPhase(STEPS[index]);
    };

    try {
      startStep(0);
      const companyPolicy = await api.knowledgeBaseDocument();
      if (!companyPolicy.sha256 || !companyPolicy.content) {
        throw new Error('The approved company knowledge-base document is empty or unavailable.');
      }

      startStep(1);
      let docs = (await api.listDocuments()).documents ?? [];
      let certInDocuments = docs.filter(isOfficialCertIn);
      if (certInDocuments.length === 0) {
        const crawl = await api.triggerCrawl(['CERT-IN'], 1);
        const crawlResults = crawl.ingested_documents?.['CERT-IN'] ?? [];
        if (!crawlResults.some((item) => ['NEW_DOC', 'DOC_UPDATED', 'DOC_UNCHANGED'].includes(item.event))) {
          const failure = crawlResults.find((item) => item.error)?.error;
          throw new Error(failure || 'Regulatory monitoring found no public CERT-In document to analyze.');
        }
        docs = (await api.listDocuments()).documents ?? [];
        certInDocuments = docs.filter(isOfficialCertIn);
      }

      targetDocument = certInDocuments.sort(
        (left, right) => new Date(right.updated_at ?? 0) - new Date(left.updated_at ?? 0),
      )[0];
      if (!targetDocument) {
        throw new Error('No active document from the official CERT-In domain is available.');
      }

      startStep(2);
      try {
        const indexed = await api.ingestEnterpriseRepository();
        const code = 'CARE_AIRLINES_ENTERPRISE_POLICY_KNOWLEDGE_BASE';
        const indexedCodes = [...(indexed.indexed ?? []), ...(indexed.unchanged ?? [])];
        const failure = (indexed.failed ?? []).find((item) => item.path?.includes('CARE Airlines Enterprise Policy'));
        if (!indexedCodes.includes(code)) {
          throw new Error(failure?.error || 'Knowledge indexing did not include the CARE Airlines policy document.');
        }
      } catch (error) {
        repositoryError = error;
      }

      startStep(3);
      let extraction;
      try {
        extraction = await api.extractObligationsSync(targetDocument.id, targetDocument.obligation_count === 0);
      } catch (error) {
        const repositoryFailure = repositoryError
          ? ` Knowledge indexing also failed: ${repositoryError.message}`
          : '';
        throw new Error(`Obligation extraction failed: ${error.message}.${repositoryFailure}`);
      }
      const obligationData = await api.documentObligations(targetDocument.doc_code);
      obligationsCount = obligationData.obligations?.length ?? extraction.obligations_extracted ?? 0;
      if (obligationsCount === 0) {
        throw new Error(`Obligation extraction returned ${extraction.status} with no obligations for ${targetDocument.doc_code}.`);
      }
      if (repositoryError) {
        throw new Error(
          `Obligation extraction saved ${obligationsCount} obligations, but knowledge indexing failed: ${repositoryError.message}`,
        );
      }

      startStep(4);
      await api.mapDocument(targetDocument.doc_code);
      const impacts = await api.mappingImpact(targetDocument.doc_code);
      mappedCount = impacts.filter((item) =>
        (item.policies?.length ?? 0) + (item.controls?.length ?? 0) + (item.systems?.length ?? 0) > 0,
      ).length;

      startStep(5);
      const analysis = await api.analyzeGaps(targetDocument.id, true);
      const report = analysis.assessments ? analysis : await api.gaps(targetDocument.id);
      const assessments = report.assessments ?? [];
      gapsCount = assessments.filter((item) =>
        !['no gap', 'compliant'].includes((item.gap_type ?? '').trim().toLowerCase()),
      ).length;
      setSummary({
        source: displayDocumentTitle(targetDocument.title),
        docCode: targetDocument.doc_code,
        obligations: obligationsCount,
        mapped: mappedCount,
        gaps: gapsCount,
        draftId: null,
        draftVersion: null,
      });

      const gap = assessments.find((item) =>
        !['no gap', 'compliant'].includes((item.gap_type ?? '').trim().toLowerCase()),
      );
      if (!gap) {
        setStep(STEPS.length);
        setMessage({
          severity: 'success',
          text: 'Regulatory analysis completed. No policy gap was identified, so no policy draft was created.',
        });
        return;
      }

      const impact = impacts.find((item) => item.obligation_id === gap.obligation_id);
      const mappedPolicy = impact?.policies?.find((item) => item.code)?.code?.split('#')[0];
      if (!mappedPolicy) {
        setStep(STEPS.length);
        setMessage({
          severity: 'warning',
          text: `Gap analysis saved ${gapsCount} gap(s), but no mapped policy was found for this obligation; no draft was generated.`,
        });
        return;
      }

      startStep(6);
      const draft = await api.generatePolicyDraft(targetDocument.id, {
        obligation_id: gap.obligation_id,
        policy_doc_code: mappedPolicy,
        effective_date: localDate(),
      });
      setSummary((current) => ({
        ...current,
        draftId: draft.version_id,
        draftVersion: draft.version,
      }));
      setStep(STEPS.length);
      setMessage({
        severity: 'success',
        text: `Live workflow complete. Policy drafting saved version ${draft.version} (${draft.version_id}); it remains pending human review.`,
      });
    } catch (error) {
      setMessage({ severity: 'error', text: error.message || 'The live workflow failed.' });
    } finally {
      ws.reload();
      setRunning(false);
    }
  };

  const runUploadedWorkflow = async () => {
    if (!uploadFile || !uploadRegulator.trim()) return;
    setUploadRunning(true);
    setUploadStep(0);
    setUploadPhase('');
    setUploadMessage(null);
    setUploadSummary(null);
    let uploaded = null;
    const startUploadStep = (index) => {
      setUploadStep(index + 1);
      setUploadPhase(UPLOAD_STEPS[index]);
    };

    try {
      startUploadStep(0);
      uploaded = await api.uploadRegulatoryFile(uploadFile, uploadRegulator, uploadTitle);

      startUploadStep(1);
      const extraction = await api.extractObligationsSync(uploaded.document_id, true);
      const obligationData = await api.documentObligations(uploaded.doc_code);
      const obligations = obligationData.obligations?.length ?? extraction.obligations_extracted ?? 0;
      if (obligations === 0) {
        throw new Error(`Obligation extraction returned ${extraction.status} with no obligations to map.`);
      }

      startUploadStep(2);
      await api.mapDocument(uploaded.doc_code);
      const impacts = await api.mappingImpact(uploaded.doc_code);
      const mapped = impacts.filter((item) =>
        (item.policies?.length ?? 0) + (item.controls?.length ?? 0) + (item.systems?.length ?? 0) > 0,
      ).length;

      startUploadStep(3);
      const analysis = await api.analyzeGaps(uploaded.document_id, true);
      const report = analysis.assessments ? analysis : await api.gaps(uploaded.document_id);
      const gaps = (report.assessments ?? []).filter((item) =>
        !['no gap', 'compliant'].includes((item.gap_type ?? '').trim().toLowerCase()),
      ).length;
      const result = {
        title: uploadTitle.trim() || uploadFile.name,
        docCode: uploaded.doc_code,
        documentId: uploaded.document_id,
        obligations,
        mapped,
        gaps,
      };
      setUploadSummary(result);
      setUploadMessage({
        severity: report.status === 'PENDING_MAPPING' ? 'warning' : 'success',
        text: report.status === 'PENDING_MAPPING'
          ? 'Regulatory monitoring, obligation extraction, policy mapping, and gap analysis ran, but some mappings are still pending. Review the document and rerun gap analysis after mapping completes.'
          : 'Regulatory monitoring, obligation extraction, policy mapping, and gap analysis completed in sequence. Policy drafting and approval remain separate steps.',
      });
      setUploadFile(null);
      setUploadTitle('');
    } catch (error) {
      if (uploaded) {
        setUploadSummary({
          title: uploadTitle.trim() || uploadFile.name,
          docCode: uploaded.doc_code,
          documentId: uploaded.document_id,
        });
      }
      setUploadMessage({
        severity: 'error',
        text: `${uploaded ? `Document ${uploaded.doc_code} was stored, but processing stopped: ` : ''}${error.message || 'The upload workflow failed.'}`,
      });
    } finally {
      ws.reload();
      setUploadRunning(false);
    }
  };

  return (
    <>
      <PageHeader
        eyebrow="Regulatory workflow"
        title="Regulatory workflow"
        subtitle="Run a real CERT-In → company policy → obligations → mappings → gap → draft workflow"
        actions={
          <Button variant="contained" onClick={runLiveWorkflow} disabled={running || uploadRunning || ws.loading}>
            {running ? 'Running workflow…' : 'Run live workflow'}
          </Button>
        }
      />

      <Box sx={{ mb: 2 }}>
        <Panel title="Upload a regulatory file">
          <Stack spacing={1.5}>
            <Stack direction={{ xs: 'column', md: 'row' }} spacing={1.5} alignItems={{ md: 'center' }}>
              <Button component="label" variant="outlined" disabled={running || uploadRunning}>
                {uploadFile?.name ?? 'Choose PDF, DOCX, or HTML'}
                <input
                  hidden
                  type="file"
                  accept=".pdf,.docx,.html,.htm,.xhtml"
                  onChange={(event) => {
                    setUploadFile(event.target.files?.[0] ?? null);
                    setUploadMessage(null);
                    setUploadSummary(null);
                  }}
                />
              </Button>
              <TextField
                size="small"
                label="Regulator"
                value={uploadRegulator}
                onChange={(event) => setUploadRegulator(event.target.value)}
                disabled={running || uploadRunning}
                sx={{ minWidth: { md: 180 } }}
              />
              <TextField
                size="small"
                label="Document title (optional)"
                value={uploadTitle}
                onChange={(event) => setUploadTitle(event.target.value)}
                disabled={running || uploadRunning}
                fullWidth
              />
              <Button
                variant="contained"
                onClick={runUploadedWorkflow}
                disabled={running || uploadRunning || ws.loading || !uploadFile || !uploadRegulator.trim()}
                sx={{
                  color: '#FFFFFF',
                  '&.Mui-disabled': { color: '#FFFFFF', WebkitTextFillColor: '#FFFFFF' },
                }}
              >
                {uploadRunning ? 'Running workflow…' : 'Upload and run'}
              </Button>
            </Stack>
            <Typography variant="caption" color="text.secondary">
              Files are stored in the regulatory repository, then obligation extraction, policy mapping, and gap analysis run in sequence.
              Keep your original file; manual uploads cannot be restored automatically from a regulator website.
            </Typography>
            {uploadRunning && (
              <Alert severity="info">
                {uploadPhase}
                <LinearProgress variant="determinate" value={(uploadStep / UPLOAD_STEPS.length) * 100} sx={{ mt: 1 }} />
              </Alert>
            )}
            {uploadMessage && <Alert severity={uploadMessage.severity}>{uploadMessage.text}</Alert>}
            {uploadSummary && (
              <Alert severity="info">
                {uploadSummary.title} ({uploadSummary.docCode})
                {uploadSummary.obligations != null && (
                  <> · {uploadSummary.obligations} obligations · {uploadSummary.mapped} mapped · {uploadSummary.gaps} gaps</>
                )}
                <Button size="small" sx={{ ml: 1 }} onClick={() => navigate('/regulations')}>
                  Open regulations
                </Button>
              </Alert>
            )}
          </Stack>
        </Panel>
      </Box>

      {message && <Alert severity={message.severity} sx={{ mb: 2 }}>{message.text}</Alert>}
      {running && (
        <Alert severity="info" sx={{ mb: 2 }}>
          {phase}
          <LinearProgress variant="determinate" value={(step / STEPS.length) * 100} sx={{ mt: 1 }} />
        </Alert>
      )}
      {summary && (
        <Alert severity="success" sx={{ mb: 2 }}>
          Source: {summary.source} ({summary.docCode}) · {summary.obligations} obligations · {summary.mapped} mapped ·
          {' '}{summary.gaps} gaps
          {summary.draftId ? ` · saved draft ${summary.draftVersion} (ID ${summary.draftId})` : ''}
          {summary.draftId && (
            <Button size="small" sx={{ ml: 1 }} onClick={() => navigate('/drafts')}>
              Open drafts
            </Button>
          )}
        </Alert>
      )}

      <LoadState loading={ws.loading} error={ws.error} onRetry={ws.reload}>
        <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr 1fr', md: 'repeat(5, 1fr)' }, gap: 2, mb: 2 }}>
          <KpiCard label="Regulations" value={ws.documents.length} tone="sky" />
          <KpiCard label="Obligations" value={ws.obligations.length} tone="teal" />
          <KpiCard label="Critical gaps" value={criticalGaps} tone="rose" />
          <KpiCard label="Published" value={published} tone="mauve" />
          <KpiCard label="Avg coverage" value={ws.complianceScore == null ? '—' : `${ws.complianceScore}%`} tone="charcoal" />
        </Box>

        <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', md: '1fr 2fr' }, gap: 2, mb: 2 }}>
          <Panel title="Workflow services">
            <Stack spacing={1.5}>
              {[
                { name: 'Regulatory monitoring', status: h ? 'Healthy' : 'ERROR' },
                {
                  name: 'Obligation extraction',
                  status: ws.obligations.length ? 'Healthy' : running && step === 3 ? 'Running' : 'No data',
                },
                {
                  name: 'Policy mapping',
                  status: ws.impacts.length ? 'Healthy' : running && step === 4 ? 'Running' : 'No data',
                },
                {
                  name: 'Gap analysis',
                  status: ws.gaps.length ? 'Healthy' : running && step === 5 ? 'Running' : 'No data',
                },
                { name: 'Repository integrity', status: h?.watchdog_active ? 'Self-Healing' : 'Healthy' },
              ].map((agent) => (
                <Stack key={agent.name} direction="row" justifyContent="space-between" alignItems="center">
                  <Typography variant="body2">{agent.name}</Typography>
                  <StatusChip value={agent.status} />
                </Stack>
              ))}
            </Stack>
          </Panel>

          <Panel title="Live workflow">
            <Stack direction="row" useFlexGap flexWrap="wrap" spacing={1} alignItems="center">
              {workflow.map((label, index) => (
                <Box key={label} sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                  <Chip label={label} variant="outlined" />
                  {index < workflow.length - 1 && <Typography color="text.secondary">→</Typography>}
                </Box>
              ))}
            </Stack>
            <Typography variant="caption" color="text.secondary" display="block" mt={2}>
              {running ? phase : step === 0
                ? 'Counts reflect API data. “Run live workflow” executes the connected services.'
                : 'Workflow run finished; use the result message above for its outcome.'}
            </Typography>
          </Panel>
        </Box>
      </LoadState>
    </>
  );
}
