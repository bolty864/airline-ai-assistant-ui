import { useCallback, useEffect, useState } from 'react';
import {
  Alert, Box, Button, Checkbox, FormControlLabel, FormGroup, Stack, TextField, Typography,
} from '@mui/material';
import { DataGrid } from '@mui/x-data-grid';
import { PageHeader, KpiCard, Panel, StatusChip, LoadState, fmtDate } from '../components/common.jsx';
import { api } from '../services/api.js';

const SOURCES = [
  { value: 'POSTGRESQL', label: 'Configured PostgreSQL schemas' },
  { value: 'FILES', label: 'Configured file roots' },
  { value: 'BLOB', label: 'Configured blob sources' },
];

const findingColumns = [
  { field: 'source_type', headerName: 'Source', width: 130 },
  { field: 'location', headerName: 'Location', flex: 1, minWidth: 200 },
  { field: 'column_name', headerName: 'Field', width: 150 },
  { field: 'data_type', headerName: 'Detected type', width: 170 },
  { field: 'classification', headerName: 'Classification', width: 190 },
  { field: 'risk', headerName: 'Risk', width: 110, renderCell: (p) => <StatusChip value={p.value} /> },
  { field: 'match_count', headerName: 'Matches', width: 110 },
];

const reportColumns = [
  { field: 'scan_id', headerName: 'Scan', width: 90 },
  { field: 'status', headerName: 'Status', width: 130, renderCell: (p) => <StatusChip value={p.value} /> },
  { field: 'source_list', headerName: 'Sources', flex: 1, minWidth: 180 },
  { field: 'finding_count', headerName: 'Findings', width: 110 },
  { field: 'started_at', headerName: 'Started', width: 190, valueFormatter: (p) => fmtDate(p.value) },
];

export default function DataDiscovery() {
  const [dashboard, setDashboard] = useState(null);
  const [reports, setReports] = useState([]);
  const [findings, setFindings] = useState([]);
  const [selectedSources, setSelectedSources] = useState([]);
  const [sampleRows, setSampleRows] = useState(100);
  const [authorized, setAuthorized] = useState(false);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);

  const refresh = useCallback(async () => {
    const [nextDashboard, nextReports, nextFindings] = await Promise.all([
      api.dataDiscoveryDashboard(),
      api.dataDiscoveryReports(20),
      api.dataDiscoveryFindings({ limit: 100 }),
    ]);
    setDashboard(nextDashboard);
    setReports(nextReports);
    setFindings(nextFindings);
    setError(null);
  }, []);

  useEffect(() => {
    refresh()
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [refresh]);

  const toggleSource = (source, checked) => {
    setSelectedSources((current) => (
      checked ? [...current, source] : current.filter((value) => value !== source)
    ));
  };

  const runScan = async () => {
    setRunning(true);
    setError(null);
    setNotice(null);
    try {
      const result = await api.dataDiscoveryScan(selectedSources, sampleRows);
      setNotice({
        severity: result.status === 'COMPLETED' ? 'success' : 'warning',
        text: `Scan ${result.scan_id} ${result.status.toLowerCase()}: ${result.summary?.findings ?? 0} finding(s).`,
      });
      await refresh();
    } catch (e) {
      setError(e.message);
    } finally {
      setRunning(false);
    }
  };

  const classifications = dashboard?.by_classification ?? {};
  const scanDisabled = running || !authorized || !selectedSources.length || sampleRows < 1 || sampleRows > 5000;

  return (
    <>
      <PageHeader
        eyebrow="Operations"
        title="Personal data discovery"
        subtitle="Scan explicitly selected, backend-configured sources for personal-data indicators."
      />

      <Alert severity="warning" sx={{ mb: 2 }}>
        A scan reads configured databases, files, or blobs. Select only sources you are authorized to inspect and
        confirm the backend points to a disposable or approved environment. Findings store field metadata and counts,
        not raw sampled values.
      </Alert>
      {notice && <Alert severity={notice.severity} sx={{ mb: 2 }}>{notice.text}</Alert>}
      {error && <Alert severity="error" sx={{ mb: 2 }}>{error}</Alert>}

      <LoadState loading={loading} error={error} onRetry={() => {
        setLoading(true);
        refresh().catch((e) => setError(e.message)).finally(() => setLoading(false));
      }}>
        <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr 1fr', md: 'repeat(4, 1fr)' }, gap: 2, mb: 2 }}>
          <KpiCard label="Fields detected" value={dashboard?.total_fields ?? 0} tone="sky" />
          <KpiCard label="Personal data" value={classifications['Personal Data'] ?? 0} tone="teal" />
          <KpiCard label="Sensitive data" value={classifications['Sensitive Personal Data'] ?? 0} tone="rose" />
          <KpiCard label="Regulatory data" value={classifications['Regulatory Data'] ?? 0} tone="mauve" />
        </Box>

        <Panel title="Run a bounded scan" sx={{ mb: 2 }}>
          <Stack spacing={2}>
            <FormGroup row>
              {SOURCES.map((source) => (
                <FormControlLabel
                  key={source.value}
                  control={(
                    <Checkbox
                      checked={selectedSources.includes(source.value)}
                      onChange={(event) => toggleSource(source.value, event.target.checked)}
                    />
                  )}
                  label={source.label}
                />
              ))}
            </FormGroup>
            <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2} alignItems={{ sm: 'center' }}>
              <TextField
                label="Sample rows per source"
                type="number"
                size="small"
                value={sampleRows}
                onChange={(event) => setSampleRows(Number(event.target.value))}
                inputProps={{ min: 1, max: 5000 }}
                sx={{ width: { xs: '100%', sm: 220 } }}
              />
              <FormControlLabel
                control={<Checkbox checked={authorized} onChange={(event) => setAuthorized(event.target.checked)} />}
                label="I confirm the selected sources are authorized and non-production."
              />
              <Button variant="contained" onClick={runScan} disabled={scanDisabled}>
                {running ? 'Scanning…' : 'Run discovery scan'}
              </Button>
            </Stack>
            <Typography variant="caption" color="text.secondary">
              AI field validation is optional and disabled by default; when enabled, it receives column metadata only.
            </Typography>
          </Stack>
        </Panel>

        <Stack spacing={2}>
          <Panel title="Recent scans">
            {reports.length ? (
              <DataGrid
                rows={reports.map((row) => ({
                  ...row,
                  source_list: (row.sources ?? []).join(', '),
                  finding_count: row.summary?.findings ?? 0,
                }))}
                columns={reportColumns}
                getRowId={(row) => row.scan_id}
                autoHeight
                disableRowSelectionOnClick
                hideFooter
              />
            ) : <Typography variant="body2" color="text.secondary">No scans yet.</Typography>}
          </Panel>

          <Panel title="Detected fields">
            {findings.length ? (
              <DataGrid
                rows={findings}
                columns={findingColumns}
                autoHeight
                disableRowSelectionOnClick
                initialState={{ pagination: { paginationModel: { pageSize: 10 } } }}
                pageSizeOptions={[10, 25]}
              />
            ) : <Typography variant="body2" color="text.secondary">No findings yet.</Typography>}
          </Panel>
        </Stack>
      </LoadState>
    </>
  );
}
