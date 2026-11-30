import { useState } from 'react';
import { Alert, Box, Button, Checkbox, Chip, FormControlLabel, LinearProgress, List, ListItem, ListItemIcon, ListItemText, Stack, Typography } from '@mui/material';
import { CheckCircleOutline, RadioButtonUnchecked } from '@mui/icons-material';
import { PageHeader, KpiCard, Panel, StatusChip, LoadState } from '../components/common.jsx';
import { useWorkspace } from '../data/WorkspaceContext.jsx';
import { api } from '../services/api.js';

const STEPS = ['Remove stored file copy', 'Watchdog restores the file', 'Document remains registered'];

export default function RepositoryHealth() {
  const ws = useWorkspace(['documents', 'health', 'obligations']);
  const health = ws.health;
  const [docCode, setDocCode] = useState(null);
  const [phase, setPhase] = useState('idle'); // idle | deleting | scanning | done | error
  const [scan, setScan] = useState(null);
  const [repositoryScan, setRepositoryScan] = useState(null);
  const [scanConfirmed, setScanConfirmed] = useState(false);
  const [repositoryScanBusy, setRepositoryScanBusy] = useState(false);
  const [repositoryScanError, setRepositoryScanError] = useState(null);
  const [error, setError] = useState(null);

  const target = docCode ?? ws.documents[0]?.doc_code;
  const running = phase === 'deleting' || phase === 'scanning';
  const stepIndex = { idle: -1, deleting: 0, scanning: 1, done: 3, error: 1 }[phase];

  const run = async () => {
    if (!target) return;
    setScan(null);
    setError(null);
    try {
      setPhase('deleting');
      await api.simulateDelete(target);
      setPhase('scanning');
      const result = await api.watchdogScan();
      setScan(result);
      setPhase('done');
      ws.reload();
    } catch (e) {
      setError(e.message);
      setPhase('error');
    }
  };

  const runRepositoryScan = async () => {
    setRepositoryScanBusy(true);
    setRepositoryScanError(null);
    setRepositoryScan(null);
    try {
      const result = await api.selfHealingScan();
      setRepositoryScan(result);
      ws.reload();
    } catch (e) {
      setRepositoryScanError(e.message);
    } finally {
      setRepositoryScanBusy(false);
    }
  };

  const progress = stepIndex < 0 ? 0 : Math.round((Math.min(stepIndex, 3) / STEPS.length) * 100);

  return (
    <>
      <PageHeader
        eyebrow="Operations"
        title="Repository health"
        subtitle="Self-healing regulatory repository"
        actions={
          <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1}>
            <Button variant="outlined" onClick={run} disabled={running || !target}>
              {running ? 'Running…' : 'Test watchdog restore'}
            </Button>
            <Button variant="contained" onClick={runRepositoryScan} disabled={repositoryScanBusy || !scanConfirmed}>
              {repositoryScanBusy ? 'Scanning…' : 'Scan repository integrity'}
            </Button>
          </Stack>
        }
      />

      <Alert severity="info" sx={{ mb: 2 }}>
        The watchdog test below removes a stored development file copy. The document record and obligations remain in
        place; the watchdog restores the file from its source.
      </Alert>
      <Alert severity="warning" sx={{ mb: 1 }}>
        The repository integrity scan checks registered regulatory sources and enterprise files; it may re-index content or rebuild published
        knowledge embeddings. Run it only against an authorized development or disposable environment.
      </Alert>
      <FormControlLabel
        sx={{ mb: 2 }}
        control={<Checkbox checked={scanConfirmed} onChange={(event) => setScanConfirmed(event.target.checked)} />}
        label="I confirm this backend uses authorized development/test resources."
      />

      <LoadState loading={ws.loading} error={ws.error} onRetry={ws.reload}>
        <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', md: 'repeat(2, 1fr)' }, gap: 2, mb: 2 }}>
          <KpiCard label="Regulatory documents" value={ws.documents.length} tone="teal" />
          <KpiCard label="Obligations extracted" value={ws.obligations.length} tone="sky" />
        </Box>

        <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', md: '3fr 2fr' }, gap: 2, mb: 2 }}>
          <Panel title="Self-heal run">
            <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap" mb={2}>
              {ws.documents.slice(0, 12).map((d) => (
                <Chip
                  key={d.id}
                  label={d.doc_code}
                  clickable
                  color={d.doc_code === target ? 'primary' : 'default'}
                  onClick={() => setDocCode(d.doc_code)}
                  disabled={running}
                />
              ))}
            </Stack>
            <LinearProgress variant="determinate" value={progress} sx={{ height: 8, borderRadius: 4, mb: 2 }} />
            <List dense>
              {STEPS.map((label, i) => {
                const done = phase === 'done' || stepIndex > i;
                return (
                  <ListItem key={label} disableGutters>
                    <ListItemIcon sx={{ minWidth: 32 }}>
                      {done ? <CheckCircleOutline color="success" fontSize="small" /> : <RadioButtonUnchecked fontSize="small" />}
                    </ListItemIcon>
                    <ListItemText primary={label} />
                  </ListItem>
                );
              })}
            </List>

            {error && <Alert severity="error" sx={{ mt: 2 }}>{error}</Alert>}
            {repositoryScanError && <Alert severity="error" sx={{ mt: 2 }}>{repositoryScanError}</Alert>}

            {scan && (
              <Box mt={2}>
                <Typography variant="body2" mb={1}>
                  Scanned {scan.scanned} · Healthy {scan.healthy} · Healed {scan.healed} · Failed {scan.failed}
                  {scan.skipped ? ' (scan already running)' : ''}
                </Typography>
                <Stack spacing={1}>
                  {(scan.actions ?? []).map((a, i) => (
                    <Stack key={`${a.doc_code}-${i}`} direction="row" spacing={1} alignItems="center">
                      <StatusChip value={a.outcome} />
                      <Typography variant="body2" fontWeight={600}>{a.doc_code}</Typography>
                      <Typography variant="caption" color="text.secondary">{a.reason}</Typography>
                    </Stack>
                  ))}
                </Stack>
              </Box>
            )}
            {repositoryScan && (
              <Box mt={2}>
                <Typography variant="body2" mb={1}>
                  Repository integrity scan: {repositoryScan.scanned} scanned · {repositoryScan.healthy} healthy ·
                  {' '}{repositoryScan.recovered} recovered · {repositoryScan.issues_detected} issues ·
                  {' '}{repositoryScan.failed} failed
                  {repositoryScan.skipped ? ' (another scan is already running)' : ''}
                </Typography>
                <Stack spacing={1}>
                  {(repositoryScan.statuses ?? []).map((item) => (
                    <Stack key={item.resource_key} direction="row" spacing={1} alignItems="center">
                      <StatusChip value={item.recovery_status} />
                      <Typography variant="body2" fontWeight={600}>{item.resource_type}</Typography>
                      <Typography variant="caption" color="text.secondary">
                        {item.resource_id ?? item.resource_key} · {item.issue_type}
                      </Typography>
                    </Stack>
                  ))}
                </Stack>
              </Box>
            )}
          </Panel>

          <Panel title="System health">
            {health ? (
              <Stack spacing={1.5}>
                <Stack direction="row" justifyContent="space-between"><Typography variant="body2">Database</Typography><StatusChip value={health.database_connected ? 'Healthy' : 'ERROR'} /></Stack>
                <Stack direction="row" justifyContent="space-between"><Typography variant="body2">Blob storage</Typography><StatusChip value={health.blob_storage_connected ? 'Healthy' : 'ERROR'} /></Stack>
                <Stack direction="row" justifyContent="space-between"><Typography variant="body2">Storage mode</Typography><Typography variant="body2" fontWeight={700}>{health.storage_mode}</Typography></Stack>
                <Stack direction="row" justifyContent="space-between"><Typography variant="body2">Watchdog</Typography><StatusChip value={health.watchdog_active ? 'Self-Healing' : 'ERROR'} /></Stack>
                <Stack direction="row" justifyContent="space-between"><Typography variant="body2">Watchdog interval</Typography><Typography variant="body2" fontWeight={700}>{health.watchdog_interval_seconds}s</Typography></Stack>
                <Stack direction="row" justifyContent="space-between"><Typography variant="body2">LLM deployment</Typography><Typography variant="body2" fontWeight={700}>{health.llm_configured ? health.llm_deployment : 'Not configured'}</Typography></Stack>
                <Stack direction="row" justifyContent="space-between"><Typography variant="body2">Embedding deployment</Typography><Typography variant="body2" fontWeight={700}>{health.embedding_configured ? health.embedding_deployment : 'Not configured'}</Typography></Stack>
                <Typography variant="caption" color="text.secondary">Configuration is displayed; Azure deployment availability is verified by an API request.</Typography>
              </Stack>
            ) : (
              <Typography variant="body2" color="text.secondary">Health endpoint unavailable.</Typography>
            )}
          </Panel>
        </Box>
      </LoadState>
    </>
  );
}
