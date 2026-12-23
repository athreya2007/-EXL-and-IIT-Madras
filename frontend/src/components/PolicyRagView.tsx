import { useCallback, useEffect, useState } from 'react'
import {
  Activity,
  BarChart3,
  BookOpen,
  CheckCircle2,
  Database,
  RefreshCw,
  Search,
  AlertTriangle,
} from 'lucide-react'
import { api } from '../api'
import type { AnalyticsResponse, PolicyCitation, RagStatusResponse } from '../types'

const EXAMPLE_QUERIES = [
  'When does modifier 59 bypass a PTP CCMI 1 edit?',
  'Explain MUE MAI 2 and MAI 3 cross-claim date-of-service aggregation.',
  'What are the Medicare rules for modifier 25 with E/M visits?',
  'How do commercial payers treat modifier 26 and TC?',
]

export function PolicyRagView() {
  const [ragStatus, setRagStatus] = useState<RagStatusResponse | null>(null)
  const [analytics, setAnalytics] = useState<AnalyticsResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [reindexing, setReindexing] = useState(false)

  const [query, setQuery] = useState(EXAMPLE_QUERIES[0])
  const [claimSetting, setClaimSetting] = useState('')
  const [payer, setPayer] = useState('')
  const [effectiveQuarter, setEffectiveQuarter] = useState('')
  const [searching, setSearching] = useState(false)
  const [results, setResults] = useState<PolicyCitation[]>([])
  const [searchBackend, setSearchBackend] = useState<string | null>(null)

  const [notice, setNotice] = useState<{ type: 'success' | 'error'; text: string } | null>(null)

  const loadData = useCallback(async () => {
    setLoading(true)
    try {
      const [statusRes, analyticsRes] = await Promise.allSettled([
        api.getRagStatus(),
        api.getAnalytics(),
      ])
      if (statusRes.status === 'fulfilled') setRagStatus(statusRes.value)
      if (analyticsRes.status === 'fulfilled') setAnalytics(analyticsRes.value)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadData()
  }, [loadData])

  async function handleReindex() {
    setReindexing(true)
    setNotice(null)
    try {
      const res = await api.reindexRag()
      setRagStatus(res)
      await loadData()
      setNotice({
        type: 'success',
        text: `Policy RAG index rebuilt (${res.chunk_count ?? res.document_count ?? 'ready'} indexed entries).`,
      })
    } catch (err) {
      setNotice({
        type: 'error',
        text: err instanceof Error ? err.message : 'Failed to reindex policies',
      })
    } finally {
      setReindexing(false)
    }
  }

  async function handleSearch() {
    if (!query.trim()) return
    setSearching(true)
    setNotice(null)
    try {
      const res = await api.searchRag({
        query: query.trim(),
        ...(claimSetting ? { claim_setting: claimSetting } : {}),
        ...(payer ? { payer } : {}),
        ...(effectiveQuarter ? { effective_quarter: effectiveQuarter } : {}),
        top_k: 6,
      })
      setResults(res.results ?? res.citations ?? [])
      setSearchBackend(res.backend ?? null)
    } catch (err) {
      setNotice({
        type: 'error',
        text: err instanceof Error ? err.message : 'Policy search failed',
      })
    } finally {
      setSearching(false)
    }
  }

  const indexBackend = ragStatus?.backend ?? ragStatus?.index_backend ?? 'qdrant_local / bm25'
  const editBreakdown = analytics?.edit_type_breakdown ?? null
  const quarterRouting = analytics?.quarter_routing ?? null

  return (
    <div className="space-y-6">
      {notice && (
        <div
          className={`flex items-center gap-2.5 rounded-xl border px-4 py-3 text-sm ${
            notice.type === 'success'
              ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-200'
              : 'border-rose-500/30 bg-rose-500/10 text-rose-200'
          }`}
        >
          {notice.type === 'success' ? (
            <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" />
          ) : (
            <AlertTriangle className="h-4 w-4 shrink-0 text-rose-400" />
          )}
          <span>{notice.text}</span>
        </div>
      )}

      {/* Top Row: RAG Status + Analytics KPIs */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <div className="rounded-2xl border border-slate-800/80 bg-slate-900/70 p-5 lg:col-span-7">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wider text-slate-400">
                <Database className="h-3.5 w-3.5 text-cyan-400" />
                Embedded Policy RAG Index
              </div>
              <p className="mt-1 text-sm text-slate-400">
                Local Qdrant vector store with Gemini embeddings &amp; automatic BM25 fallback.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <button
                onClick={() => void loadData()}
                disabled={loading}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800/80 px-2.5 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-50"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
                Refresh
              </button>
              <button
                onClick={() => void handleReindex()}
                disabled={reindexing}
                className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-cyan-500 to-indigo-500 px-3.5 py-1.5 text-xs font-semibold text-white shadow-lg shadow-cyan-500/20 hover:from-cyan-400 hover:to-indigo-400 disabled:opacity-60"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${reindexing ? 'animate-spin' : ''}`} />
                {reindexing ? 'Reindexing...' : 'Reindex Policies'}
              </button>
            </div>
          </div>

          <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
            <StatTile label="Backend" value={indexBackend} />
            <StatTile
              label="Policy Files"
              value={String(ragStatus?.policy_files ?? ragStatus?.document_count ?? '—')}
            />
            <StatTile
              label="Indexed Chunks"
              value={String(ragStatus?.chunk_count ?? ragStatus?.document_count ?? '—')}
            />
            <StatTile
              label="Embed Model"
              value={ragStatus?.embedding_model ?? 'gemini-embedding-001'}
            />
          </div>
        </div>

        <div className="rounded-2xl border border-slate-800/80 bg-slate-900/70 p-5 lg:col-span-5">
          <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wider text-slate-400">
            <BarChart3 className="h-3.5 w-3.5 text-indigo-400" />
            Live Engine Analytics
          </div>
          <div className="mt-4 grid grid-cols-2 gap-3">
            <StatTile
              label="Snapshot Version"
              value={analytics?.snapshot_version != null ? `v${analytics.snapshot_version}` : '—'}
            />
            <StatTile
              label="Active Rules"
              value={String(
                analytics?.active_rule_count ?? analytics?.custom_rule_count ?? analytics?.total_rules ?? '—',
              )}
            />
            <StatTile
              label="Loaded Quarters"
              value={
                (analytics?.active_quarters ?? analytics?.loaded_quarters)?.join(', ') || '2026Q4'
              }
            />
            <StatTile
              label="Reload Events"
              value={String((analytics?.recent_reloads ?? analytics?.reload_history)?.length ?? 0)}
            />
          </div>
        </div>
      </div>

      {/* Semantic Policy Search */}
      <div className="rounded-2xl border border-slate-800/80 bg-slate-900/70 p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
            <BookOpen className="h-4 w-4 text-cyan-400" />
            Semantic Policy Search &amp; Citations
          </div>
          {searchBackend && (
            <span className="rounded-full border border-indigo-500/40 bg-indigo-500/15 px-2.5 py-0.5 font-mono text-[11px] text-indigo-300">
              backend: {searchBackend}
            </span>
          )}
        </div>

        <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-12">
          <div className="md:col-span-6">
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') void handleSearch()
              }}
              placeholder="Search Medicare NCCI Manual, MUE rules, modifier policies..."
              className="w-full rounded-xl border border-slate-700 bg-slate-950/80 px-3.5 py-2.5 text-sm text-slate-100 placeholder-slate-500 outline-none focus:border-cyan-500"
            />
          </div>
          <select
            value={claimSetting}
            onChange={(e) => setClaimSetting(e.target.value)}
            className="rounded-xl border border-slate-700 bg-slate-950/80 px-3 py-2 text-xs text-slate-200 outline-none md:col-span-2"
          >
            <option value="">All Settings</option>
            <option value="practitioner">practitioner</option>
            <option value="hospital">hospital</option>
            <option value="dme">dme</option>
          </select>
          <select
            value={payer}
            onChange={(e) => setPayer(e.target.value)}
            className="rounded-xl border border-slate-700 bg-slate-950/80 px-3 py-2 text-xs text-slate-200 outline-none md:col-span-2"
          >
            <option value="">All Payers</option>
            <option value="medicare">medicare</option>
            <option value="commercial_bcbs">commercial_bcbs</option>
          </select>
          <select
            value={effectiveQuarter}
            onChange={(e) => setEffectiveQuarter(e.target.value)}
            className="rounded-xl border border-slate-700 bg-slate-950/80 px-3 py-2 text-xs text-slate-200 outline-none md:col-span-2"
          >
            <option value="">All Quarters</option>
            <option value="2026Q4">2026Q4</option>
            <option value="2027Q1">2027Q1</option>
          </select>
        </div>

        <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap gap-1.5">
            {EXAMPLE_QUERIES.map((q, idx) => (
              <button
                key={idx}
                onClick={() => setQuery(q)}
                className="rounded-md border border-slate-800 bg-slate-800/50 px-2 py-1 text-[11px] text-slate-400 hover:border-slate-700 hover:text-slate-200"
              >
                Query {idx + 1}
              </button>
            ))}
          </div>
          <button
            onClick={() => void handleSearch()}
            disabled={searching || !query.trim()}
            className="inline-flex items-center gap-2 rounded-xl bg-slate-100 px-4 py-2 text-xs font-semibold text-slate-950 transition hover:bg-white disabled:opacity-60"
          >
            <Search className="h-3.5 w-3.5" />
            {searching ? 'Searching...' : 'Search Policies'}
          </button>
        </div>

        {/* Citation Results */}
        <div className="mt-5 grid grid-cols-1 gap-3 md:grid-cols-2">
          {results.length > 0 ? (
            results.map((cit, idx) => (
              <div
                key={`${cit.doc_id ?? idx}-${idx}`}
                className="rounded-xl border border-slate-800 bg-slate-950/70 p-4"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="font-semibold text-cyan-300 text-xs">
                    {cit.title ?? cit.doc_id ?? 'Policy Citation'}
                  </div>
                  <div className="flex items-center gap-1.5">
                    {cit.effective_quarter && (
                      <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                        {cit.effective_quarter}
                      </span>
                    )}
                    {cit.score != null && (
                      <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 font-mono text-[10px] text-emerald-300">
                        {Number(cit.score).toFixed(2)}
                      </span>
                    )}
                  </div>
                </div>
                <div className="mt-1 flex flex-wrap gap-2 text-[10px] text-slate-400">
                  {cit.section && <span>{cit.section}</span>}
                  {cit.payer && <span className="rounded bg-slate-900 px-1.5 py-0.5">{cit.payer}</span>}
                  {cit.claim_setting && (
                    <span className="rounded bg-slate-900 px-1.5 py-0.5">{cit.claim_setting}</span>
                  )}
                </div>
                {cit.excerpt && (
                  <p className="mt-2 text-xs leading-relaxed text-slate-300">{cit.excerpt}</p>
                )}
                {cit.source_file && (
                  <div className="mt-2 font-mono text-[10px] text-slate-500">{cit.source_file}</div>
                )}
              </div>
            ))
          ) : (
            <div className="col-span-full flex h-28 flex-col items-center justify-center rounded-xl border border-dashed border-slate-800 bg-slate-950/40 text-center">
              <Activity className="h-5 w-5 text-slate-600" />
              <p className="mt-2 text-xs text-slate-500">
                Enter a clinical policy query and click Search Policies to retrieve grounded citations.
              </p>
            </div>
          )}
        </div>
      </div>

      {/* Breakdown Row from Analytics */}
      {(editBreakdown || quarterRouting) && (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {quarterRouting && Object.keys(quarterRouting).length > 0 && (
            <div className="rounded-2xl border border-slate-800/80 bg-slate-900/70 p-5">
              <h3 className="text-sm font-semibold text-slate-100">Quarter Routing Summary</h3>
              <div className="mt-3 space-y-2">
                {Object.entries(quarterRouting).map(([q, count]) => (
                  <div
                    key={q}
                    className="flex items-center justify-between rounded-lg bg-slate-950/60 px-3 py-2 text-xs"
                  >
                    <span className="font-mono text-slate-200">{q}</span>
                    <span className="font-mono font-semibold text-cyan-300">
                      {Number(count).toLocaleString()}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}
          {editBreakdown && Object.keys(editBreakdown).length > 0 && (
            <div className="rounded-2xl border border-slate-800/80 bg-slate-900/70 p-5">
              <h3 className="text-sm font-semibold text-slate-100">Edit Type Distribution</h3>
              <div className="mt-3 space-y-2">
                {Object.entries(editBreakdown).map(([t, count]) => (
                  <div
                    key={t}
                    className="flex items-center justify-between rounded-lg bg-slate-950/60 px-3 py-2 text-xs"
                  >
                    <span className="font-mono text-slate-200">{t}</span>
                    <span className="font-mono font-semibold text-amber-300">
                      {Number(count).toLocaleString()}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

function StatTile({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
      <div className="text-[10px] uppercase tracking-wider text-slate-500">{label}</div>
      <div className="mt-1 truncate font-mono text-xs font-semibold text-slate-100" title={value}>
        {value}
      </div>
    </div>
  )
}
