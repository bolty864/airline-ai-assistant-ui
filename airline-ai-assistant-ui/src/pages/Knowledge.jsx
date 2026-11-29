import { useEffect, useState } from 'react';
import { Alert, Box, Button, Card, CardContent, Stack, Tab, Tabs, Typography } from '@mui/material';
import { DataGrid } from '@mui/x-data-grid';
import { PageHeader, StatusChip, LoadState, EmptyState } from '../components/common.jsx';
import { useWorkspace } from '../data/WorkspaceContext.jsx';
import { api } from '../services/api.js';

const policyColumns = [
  { field: 'code', headerName: 'Code', width: 120 },
  { field: 'name', headerName: 'Name', flex: 1, minWidth: 220 },
  { field: 'sections', headerName: 'Sections linked', width: 170 },
  { field: 'links', headerName: 'Obligations linked', width: 170 },
];

const controlColumns = [
  { field: 'code', headerName: 'Control', width: 120 },
  { field: 'name', headerName: 'Name', flex: 1, minWidth: 220 },
  { field: 'links', headerName: 'Obligations linked', width: 170 },
  { field: 'relevance', headerName: 'Best relevance', width: 150, valueFormatter: (p) => (p.value == null ? '—' : `${p.value}%`) },
  { field: 'review_status', headerName: 'Review', width: 130, renderCell: (p) => <StatusChip value={p.value} /> },
];

function aggregate(impacts, listKey) {
  const map = new Map();
  impacts.forEach((imp) => {
    (imp[listKey] ?? []).forEach((a) => {
      const row = map.get(a.code) ?? { id: a.code, code: a.code, name: a.name, sections: new Set(), links: 0, relevance: null, review_status: null };
      row.links += 1;
      if (a.section) row.sections.add(a.section);
      row.relevance = Math.max(row.relevance ?? 0, a.relevance ?? 0) || row.relevance;
      row.review_status = row.review_status ?? a.review_status ?? null;
      map.set(a.code, row);
    });
  });
  return [...map.values()].map((r) => ({ ...r, sections: [...r.sections].join(', ') || '—' }));
}

export default function Knowledge() {
  const ws = useWorkspace(['impacts']);
  const [tab, setTab] = useState(0);
  const [document, setDocument] = useState(null);
  const [documentError, setDocumentError] = useState(null);

  const policies = aggregate(ws.impacts, 'policies');
  const controls = aggregate(ws.impacts, 'controls');

  useEffect(() => {
    let active = true;
    api.knowledgeBaseDocument().then((result) => {
      if (active) setDocument(result);
    }).catch((error) => {
      if (active) setDocumentError(error.message);
    });
    return () => { active = false; };
  }, []);

  return (
    <>
      <PageHeader eyebrow="Knowledge hub" title="Policies, SOPs & controls" subtitle="Enterprise repository as seen through obligation mappings" />

      <Tabs value={tab} onChange={(_, v) => setTab(v)} sx={{ mb: 2 }}>
        <Tab label="Policies" />
        <Tab label="SOPs" />
        <Tab label="Controls" />
        <Tab label="Version history" />
        <Tab label="Company policy DOCX" />
      </Tabs>

      {tab === 4 ? (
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
      ) : (
        <LoadState loading={ws.loading} error={ws.error} onRetry={ws.reload}>
          {tab === 0 && (
            <Card>
              {policies.length === 0 ? <EmptyState text="No policies linked to obligations yet." /> : (
                <DataGrid rows={policies} columns={policyColumns} autoHeight disableRowSelectionOnClick hideFooter />
              )}
            </Card>
          )}
          {tab === 1 && (
            <Card><EmptyState text="The API has no SOP listing endpoint yet." /></Card>
          )}
          {tab === 2 && (
            <Card>
              {controls.length === 0 ? <EmptyState text="No controls linked to obligations yet." /> : (
                <DataGrid rows={controls} columns={controlColumns} autoHeight disableRowSelectionOnClick hideFooter />
              )}
            </Card>
          )}
          {tab === 3 && (
            <Alert severity="info" variant="outlined">The API has no version history endpoint yet.</Alert>
          )}
        </LoadState>
      )}
    </>
  );
}
