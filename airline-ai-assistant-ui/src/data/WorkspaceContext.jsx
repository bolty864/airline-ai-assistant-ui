import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { api } from '../services/api.js';

const WorkspaceContext = createContext(null);

const DOC_LEVEL_KEYS = ['obligations', 'gaps', 'impacts', 'tasks'];
const ALL_KEYS = ['documents', 'health', 'audit', ...DOC_LEVEL_KEYS];

const SIMPLE_FETCH = {
  documents: async () => (await api.listDocuments()).documents ?? [],
  health: () => api.health().catch(() => null),
  audit: async () => (await api.auditLogs(100)).logs ?? [],
};

const DOC_FETCH = {
  obligations: (doc) => api.documentObligations(doc.doc_code),
  impacts: (doc) => api.mappingImpact(doc.doc_code),
  gaps: (doc) => api.gaps(doc.id),
  tasks: (doc) => api.remediationTasks(doc.id),
};

function flattenItems(key, doc, value) {
  switch (key) {
    case 'obligations':
      return (value?.obligations ?? []).map((o) => ({ ...o, doc_code: doc.doc_code }));
    case 'impacts':
      return (value ?? []).map((i) => ({ ...i, doc_code: doc.doc_code }));
    case 'gaps':
      return (value?.assessments ?? []).map((g) => ({ ...g, doc_code: doc.doc_code, document_id: doc.id }));
    case 'tasks':
      return (value?.tasks ?? []).map((t) => ({ ...t, doc_code: doc.doc_code }));
    default:
      return [];
  }
}

export function WorkspaceProvider({ children }) {
  const cacheRef = useRef({});
  const inflightRef = useRef(new Map());
  const [perDoc, setPerDoc] = useState([]);
  const [nonce, setNonce] = useState(0);
  const publish = useCallback(() => setNonce((n) => n + 1), []);

  async function fetchKeyData(key) {
    if (SIMPLE_FETCH[key]) return SIMPLE_FETCH[key]();

    const docs = await ensureKey('documents');
    const results = await Promise.all(
      docs.map(async (doc) => {
        let value = null;
        try {
          value = await DOC_FETCH[key](doc);
        } catch {
          value = null; // a document that is not ready yet (409) must not break the rest
        }
        return { doc, key, items: flattenItems(key, doc, value), stats: value?.stats ?? null };
      })
    );

    setPerDoc((prev) => {
      const next = [...prev];
      results.forEach((r) => {
        const i = next.findIndex((e) => e.doc.id === r.doc.id);
        const entry = { ...(i >= 0 ? next[i] : { doc: r.doc }), [r.key]: r.items };
        if (r.key === 'gaps') entry.gapStats = r.stats;
        if (i >= 0) next[i] = entry;
        else next.push(entry);
      });
      return next;
    });
    return results.flatMap((r) => r.items);
  }

  async function ensureKey(key) {
    const existing = cacheRef.current[key];
    if (existing?.status === 'ready') return existing.data;
    if (inflightRef.current.has(key)) return inflightRef.current.get(key);

    cacheRef.current[key] = { status: 'loading' };
    publish();
    const p = fetchKeyData(key).then(
      (data) => {
        cacheRef.current[key] = { status: 'ready', data };
        publish();
        return data;
      },
      (e) => {
        cacheRef.current[key] = { status: 'error', error: e?.message || 'Could not load data' };
        publish();
        throw e;
      }
    );
    const wrapped = p.finally(() => inflightRef.current.delete(key));
    inflightRef.current.set(key, wrapped);
    return wrapped;
  }

  function ensureKeys(keys) {
    keys.forEach((k) => {
      ensureKey(k).catch(() => {});
    });
  }

  function reloadKeys(keys) {
    const stale = new Set(keys);
    if (keys.some((k) => DOC_LEVEL_KEYS.includes(k))) stale.add('documents');
    stale.forEach((k) => {
      delete cacheRef.current[k];
      inflightRef.current.delete(k);
    });
    publish();
    keys.forEach((k) => {
      ensureKey(k).catch(() => {});
    });
  }

  const value = useMemo(() => {
    const entry = (k) => cacheRef.current[k];
    const ready = (k) => (entry(k)?.status === 'ready' ? entry(k).data : undefined);

    const gaps = ready('gaps') ?? [];
    const gapStats = perDoc.reduce(
      (acc, e) => {
        const s = e.gapStats;
        if (!s) return acc;
        acc.total += s.total ?? 0;
        acc.compliant += s.compliant ?? 0;
        acc.with_gaps += s.with_gaps ?? 0;
        acc.needs_review += s.needs_review ?? 0;
        Object.entries(s.by_risk ?? {}).forEach(([k, v]) => {
          acc.by_risk[k] = (acc.by_risk[k] ?? 0) + v;
        });
        return acc;
      },
      { total: 0, compliant: 0, with_gaps: 0, needs_review: 0, by_risk: {} }
    );

    const complianceScore = gaps.length
      ? Math.round(gaps.reduce((sum, g) => sum + (g.coverage_score ?? 0), 0) / gaps.length)
      : null;

    return {
      ensureKeys,
      reloadKeys,
      statusOf: (k) => entry(k)?.status ?? 'loading',
      errorOf: (k) => (entry(k)?.status === 'error' ? entry(k).error : null),
      data: {
        documents: ready('documents') ?? [],
        health: ready('health') ?? null,
        audit: ready('audit') ?? [],
        obligations: ready('obligations') ?? [],
        impacts: ready('impacts') ?? [],
        gaps,
        tasks: ready('tasks') ?? [],
        perDoc,
        gapStats,
        complianceScore,
      },
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [nonce, perDoc]);

  return <WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider>;
}

// useWorkspace(['documents', 'gaps']) fetches only what the page shows and
// reuses anything already loaded by other pages.
export function useWorkspace(keys) {
  const ctx = useContext(WorkspaceContext);
  if (!ctx) throw new Error('useWorkspace must be used inside WorkspaceProvider');

  const requested = keys ?? ALL_KEYS;
  const sig = requested.join(',');
  useEffect(() => {
    ctx.ensureKeys(sig.split(','));
  }, [ctx, sig]);

  const loading = requested.some((k) => ctx.statusOf(k) === 'loading');
  const error = requested.reduce((acc, k) => acc ?? ctx.errorOf(k), null);

  return { ...ctx.data, loading, error, reload: () => ctx.reloadKeys(requested) };
}

// [{ code, count }] for charts and chips
export function countBy(items, keyFn) {
  const m = new Map();
  items.forEach((it) => {
    const k = keyFn(it) ?? 'Unknown';
    m.set(k, (m.get(k) ?? 0) + 1);
  });
  return [...m.entries()].map(([code, count]) => ({ code, count }));
}

// Mapped policy and control assets still waiting for a human decision
export function pendingAssets(impacts) {
  return impacts.flatMap((imp) =>
    [...(imp.policies ?? []), ...(imp.controls ?? [])]
      .filter((a) => a.review_status === 'PROPOSED')
      .map((a) => ({
        ...a,
        key: `${imp.obligation_id}-${a.code}`,
        obligation_id: imp.obligation_id,
        clause: imp.clause,
        doc_code: imp.doc_code,
      }))
  );
}
