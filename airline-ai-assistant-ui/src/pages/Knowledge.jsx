import { useEffect, useMemo, useState } from 'react';
import { Alert, Box, Button, Card, CardContent, MenuItem, Stack, Tab, Tabs, TextField, Typography } from '@mui/material';
import { DataGrid } from '@mui/x-data-grid';
import { PageHeader, EmptyState, displayDocumentTitle } from '../components/common.jsx';
import { api } from '../services/api.js';

const documentColumns = [
  { field: 'doc_code', headerName: 'Code', width: 230 },
  { field: 'title', headerName: 'Title', flex: 1, minWidth: 240, renderCell: (params) => displayDocumentTitle(params.value) },
  { field: 'version_tag', headerName: 'Source version', width: 140 },
  { field: 'section_count', headerName: 'Sections', width: 110 },
  { field: 'filename', headerName: 'File', flex: 1, minWidth: 220 },
];

const controlColumns = [
  { field: 'code', headerName: 'Control', width: 160 },
  { field: 'name', headerName: 'Name', flex: 1, minWidth: 220 },
  { field: 'control_type', headerName: 'Type', width: 150 },
  { field: 'owner_function', headerName: 'Owner', width: 180 },
  { field: 'frequency', headerName: 'Frequency', width: 150 },
  { field: 'policy_doc_code', headerName: 'Policy', width: 220 },
  { field: 'obligation_count', headerName: 'Obligations linked', width: 160 },
];

const systemColumns = [
  { field: 'code', headerName: 'System', width: 200 },
  { field: 'name', headerName: 'Name', flex: 1, minWidth: 240 },
  { field: 'owner_function', headerName: 'Owner', width: 180 },
  { field: 'obligation_count', headerName: 'Obligations linked', width: 160 },
];

const versionColumns = [
  { field: 'version_number', headerName: 'Version', width: 130 },
  { field: 'version_status', headerName: 'Governance status', width: 180 },
  { field: 'effective_date', headerName: 'Effective', width: 130 },
  { field: 'expiry_date', headerName: 'Expires', width: 130 },
  { field: 'published_by', headerName: 'Published by', width: 180 },
  { field: 'created_at', headerName: 'Created', flex: 1, minWidth: 190 },
];

export default function Knowledge() {
  const [tab, setTab] = useState(0);
  const [repository, setRepository] = useState(null);
  const [repositoryError, setRepositoryError] = useState(null);
  const [repositoryLoading, setRepositoryLoading] = useState(true);
  const [document, setDocument] = useState(null);
  const [documentError, setDocumentError] = useState(null);
  const [historyDocId, setHistoryDocId] = useState('');
  const [versions, setVersions] = useState([]);
  const [versionsError, setVersionsError] = useState(null);
  const [versionsLoading, setVersionsLoading] = useState(false);

  const documents = repository?.documents ?? [];
  const policies = useMemo(() => documents.filter((item) => item.doc_type === 'POLICY'), [documents]);
  const sops = useMemo(() => documents.filter((item) => item.doc_type === 'SOP'), [documents]);
  const selectedHistoryDoc = documents.find((item) => String(item.id) === String(historyDocId));

  useEffect(() => {
    let active = true;
    api.repositoryAssets().then((result) => {
      if (!active) return;
      setRepository(result);
      setHistoryDocId((current) => current || String(result.documents?.[0]?.id ?? ''));
    }).catch((error) => {
      if (active) setRepositoryError(error.message);
    }).finally(() => {
      if (active) setRepositoryLoading(false);
    });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    let active = true;
    api.knowledgeBaseDocument().then((result) => {
      if (active) setDocument(result);
    }).catch((error) => {
      if (active) setDocumentError(error.message);
    });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!selectedHistoryDoc) {
      setVersions([]);
      return undefined;
    }
    let active = true;
    setVersionsLoading(true);
    setVersionsError(null);
    api.governanceVersions(selectedHistoryDoc.id, selectedHistoryDoc.doc_type).then((result) => {
      if (active) setVersions(result ?? []);
    }).catch((error) => {
      if (active) setVersionsError(error.message);
    }).finally(() => {
      if (active) setVersionsLoading(false);
    });
    return () => { active = false; };
  }, [selectedHistoryDoc?.id, selectedHistoryDoc?.doc_type]);

  const reloadRepository = () => {
    setRepositoryLoading(true);
    setRepositoryError(null);
    api.repositoryAssets().then((result) => {
      setRepository(result);
      setHistoryDocId((current) => current || String(result.documents?.[0]?.id ?? ''));
    }).catch((error) => setRepositoryError(error.message)).finally(() => setRepositoryLoading(false));
  };

  const currentSourceVersion = selectedHistoryDoc ? [{
    id: `source-${selectedHistoryDoc.id}`,
    version_number: selectedHistoryDoc.version_tag ?? 'unversioned',
    version_status: `Indexed source · ${selectedHistoryDoc.status}`,
    effective_date: '—',
    expiry_date: '—',
    published_by: '—',
    created_at: selectedHistoryDoc.indexed_at ?? '—',
  }] : [];
  const historyRows = [
    ...currentSourceVersion,
    ...versions.map((version) => ({ ...version, id: `governance-${version.id}` })),
  ];

  return (
    <>
      <PageHeader eyebrow="Knowledge hub" title="Policies, SOPs & controls" subtitle="Indexed enterprise repository and governed knowledge versions" />

      {repositoryError && <Alert severity="error" sx={{ mb: 2 }} action={<Button color="inherit" size="small" onClick={reloadRepository}>Retry</Button>}>Could not load the indexed repository: {repositoryError}</Alert>}

      <Tabs value={tab} onChange={(_, value) => setTab(value)} sx={{ mb: 2 }} variant="scrollable" scrollButtons="auto">
        <Tab label={`Policies (${policies.length})`} />
        <Tab label={`SOPs (${sops.length})`} />
        <Tab label={`Controls (${repository?.controls?.length ?? 0})`} />
        <Tab label={`Systems (${repository?.systems?.length ?? 0})`} />
        <Tab label="Version history" />
        <Tab label="Company policy DOCX" />
      </Tabs>

      {repositoryLoading ? (
        <Typography color="text.secondary">Loading indexed policies, SOPs, controls and systems…</Typography>
      ) : (
        <>
          {tab === 0 && (
            <Card>{policies.length ? <DataGrid rows={policies} columns={documentColumns} getRowId={(row) => row.id} autoHeight disableRowSelectionOnClick hideFooter /> : <EmptyState text="No indexed policies. Add a policy to the enterprise repository and refresh indexed knowledge." />}</Card>
          )}
          {tab === 1 && (
            <Card>{sops.length ? <DataGrid rows={sops} columns={documentColumns} getRowId={(row) => row.id} autoHeight disableRowSelectionOnClick hideFooter /> : <EmptyState text="No indexed SOPs. Add an SOP to the enterprise repository and refresh indexed knowledge." />}</Card>
          )}
          {tab === 2 && (
            <Card>{repository?.controls?.length ? <DataGrid rows={repository.controls.map((row) => ({ ...row, id: row.code }))} columns={controlColumns} autoHeight disableRowSelectionOnClick hideFooter /> : <EmptyState text="No active controls found in the indexed control register." />}</Card>
          )}
          {tab === 3 && (
            <Card>{repository?.systems?.length ? <DataGrid rows={repository.systems.map((row) => ({ ...row, id: row.code }))} columns={systemColumns} autoHeight disableRowSelectionOnClick hideFooter /> : <EmptyState text="No active systems found in the indexed system register." />}</Card>
          )}
          {tab === 4 && (
            <Stack spacing={2}>
              <TextField select label="Repository document" value={historyDocId} onChange={(event) => setHistoryDocId(event.target.value)} sx={{ maxWidth: 560 }}>
                {documents.map((item) => <MenuItem key={item.id} value={String(item.id)}>{displayDocumentTitle(item.title)} ({item.doc_type})</MenuItem>)}
              </TextField>
              {versionsError && <Alert severity="error">{versionsError}</Alert>}
              <Card>
                {versionsLoading ? <CardContent><Typography color="text.secondary">Loading version history…</Typography></CardContent>
                  : historyRows.length ? <DataGrid rows={historyRows} columns={versionColumns} autoHeight disableRowSelectionOnClick hideFooter />
                    : <EmptyState text="No indexed or governed versions found for this document." />}
              </Card>
              {selectedHistoryDoc && versions.length === 0 && (
                <Alert severity="info">Showing the current indexed source version. No governed knowledge versions have been created for this document yet.</Alert>
              )}
            </Stack>
          )}
        </>
      )}

      {tab === 5 && (
        <Card>
          <CardContent>
            <Stack direction={{ xs: 'column', sm: 'row' }} justifyContent="space-between" spacing={2}>
              <Box>
                <Typography variant="h6" fontWeight={700}>
                  {document?.filename ?? 'CARE Airlines Enterprise Policy Knowledge Base.docx'}
                </Typography>
                <Typography variant="body2" color="text.secondary">
                  Blob container: {document?.container ?? 'knowledge-base'}
                </Typography>
                {document?.sha256 && (
                  <Typography variant="caption" color="text.secondary" sx={{ overflowWrap: 'anywhere' }}>
                    SHA-256: {document.sha256}
                  </Typography>
                )}
              </Box>
              <Button component="a" href={api.knowledgeBaseDocumentDownloadUrl()} variant="outlined">
                Download approved DOCX
              </Button>
            </Stack>
            {documentError ? (
              <Alert severity="error" sx={{ mt: 2 }}>{documentError}</Alert>
            ) : document ? (
              <Box sx={{ mt: 2, maxHeight: 640, overflow: 'auto', p: 2, bgcolor: 'action.hover', borderRadius: 1 }}>
                <Typography component="pre" variant="body2" sx={{
                  whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', fontFamily: 'inherit', m: 0,
                }}>
                  {document.content}
                </Typography>
              </Box>
            ) : <Typography sx={{ mt: 2 }} color="text.secondary">Loading the approved document…</Typography>}
          </CardContent>
        </Card>
      )}
    </>
  );
}
