import { useState } from 'react'
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Clock,
  Database,
  Gauge,
  History,
  Layers,
  Play,
  RefreshCw,
  ShieldCheck,
  Zap,
} from 'lucide-react'
import { api } from '../api'
import type { EngineStatusResponse, ReloadEvent, StreamRunResponse } from '../types'

interface Props {
  status: EngineStatusResponse | null
  onRefreshStatus: () => Promise<void>
  loadingStatus: boolean
}

const SAMPLE_PRESETS = [10_000, 50_000, 100_000, 250_000, 1_000_000]

export function EngineMonitorView({ status, onRefreshStatus, loadingStatus }: Props) {
  const [sampleSize, setSampleSize] = useState<number>(100_000)
  const [runningStream, setRunningStream] = useState(false)
  const [reloading, setReloading] = useState(false)
  const [streamResult, setStreamResult] = useState<StreamRunResponse | null>(null)
  const [notice, setNotice] = useState<{ type: 'success' | 'error'; text: string } | null>(null)

  const loadedQuarters = (status?.active_quarters ?? status?.loaded_quarters ?? ['2026Q4']) as string[]
  const stagedQuarters = (status?.staged_quarters ?? ['2027Q1']) as string[]
  const allQuarters = Array.from(new Set([...loadedQuarters, ...stagedQuarters, '2026Q4', '2027Q1'])).sort()
  const is2027Loaded = loadedQuarters.includes('2027Q1')
  const snapshotVersion = status?.snapshot_version ?? 1
  const activeRuleCount = status?.active_rule_count ?? status?.custom_rule_count ?? 0

  const reloadEvents: ReloadEvent[] =
    streamResult?.reload_events?.length
      ? streamResult.reload_events
      : status?.reload_history ?? status?.reload_events ?? []

  const throughput =
    streamResult?.throughput_lps ?? streamResult?.lines_per_sec ?? null
  const elapsedS = streamResult?.elapsed_s ?? null
  const firedEdits =
    streamResult?.fired_edits_count ?? streamResult?.fired_edits ?? null
  const droppedLines = streamResult?.dropped_lines ?? 0
  const linesProcessed =
    streamResult?.lines_processed ?? streamResult?.total_lines ?? null

  const quarterRouting =
    streamResult?.quarter_routing ?? streamResult?.quarter_breakdown ?? null
  const editBreakdown = streamResult?.edit_type_breakdown ?? null

  const totalRouted = quarterRouting
    ? Object.values(quarterRouting).reduce((acc, v) => acc + Number(v || 0), 0)
    : 0

  async function handleHotReload(quarter: string) {
    setReloading(true)
    setNotice(null)
    try {
      await api.hotReloadQuarter(quarter)
      await onRefreshStatus()
      setNotice({
        type: 'success',
        text: `Atomic hot reload triggered for ${quarter}. Snapshot swapped with zero dropped lines.`,
      })
    } catch (err) {
      setNotice({
        type: 'error',
        text: err instanceof Error ? err.message : `Failed to hot-reload ${quarter}`,
      })
    } finally {
      setReloading(false)
    }
  }

  async function handleRunStream() {
    setRunningStream(true)
    setNotice(null)
    try {
      const res = await api.runStreamAudit(sampleSize)
      setStreamResult(res)
      await onRefreshStatus()
      setNotice({
        type: 'success',
        text: `Stream audit complete: ${(res.lines_processed ?? res.total_lines ?? sampleSize).toLocaleString()} lines evaluated.`,
      })
    } catch (err) {
      setNotice({
        type: 'error',
        text: err instanceof Error ? err.message : 'Stream audit failed',
      })
    } finally {
      setRunningStream(false)
    }
  }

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

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <div className="rounded-2xl border border-slate-800/80 bg-slate-900/70 p-5 backdrop-blur lg:col-span-7">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div>
              <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wider text-slate-400">
                <Database className="h-3.5 w-3.5 text-cyan-400" />
                Active CMS Table Snapshots
              </div>
              <p className="mt-1 text-sm text-slate-400">
                Zero-lock immutable reference swap with strict DOS-to-quarter routing.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <div className="flex items-center gap-2 rounded-lg border border-cyan-500/30 bg-cyan-500/10 px-3 py-1.5">
                <Layers className="h-4 w-4 text-cyan-400" />
                <span className="text-xs text-cyan-200/80">Snapshot</span>
                <span className="font-mono text-sm font-semibold text-cyan-300">
                  v{snapshotVersion}
                </span>
              </div>
              <button
                onClick={() => void onRefreshStatus()}
                disabled={loadingStatus}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800/80 px-2.5 py-1.5 text-xs font-medium text-slate-200 transition hover:bg-slate-700/80 disabled:opacity-50"
                title="Refresh status"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${loadingStatus ? 'animate-spin' : ''}`} />
                Refresh
              </button>
            </div>
          </div>

          <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
            {allQuarters.map((q) => {
              const active = loadedQuarters.includes(q)
              return (
                <div
                  key={q}
                  className={`flex items-center justify-between rounded-xl border p-3.5 transition ${
                    active
                      ? 'border-emerald-500/30 bg-emerald-500/5'
                      : 'border-amber-500/30 bg-amber-500/5'
                  }`}
                >
                  <div className="flex items-center gap-3">
                    <span
                      className={`h-2.5 w-2.5 rounded-full ${
                        active
                          ? 'bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.7)]'
                          : 'bg-amber-400/80'
                      }`}
                    />
                    <div>
                      <div className="font-mono text-sm font-semibold text-slate-100">{q}</div>
                      <div className="text-xs text-slate-400">
                        {active ? 'Active in RAM snapshot' : 'Staged Parquet on disk'}
                      </div>
                    </div>
                  </div>
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold uppercase tracking-wide ${
                      active
                        ? 'bg-emerald-500/15 text-emerald-300'
                        : 'bg-amber-500/15 text-amber-300'
                    }`}
                  >
                    {active ? 'Active' : 'Staged'}
                  </span>
                </div>
              )
            })}
          </div>

          <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-slate-800/80 pt-4">
            <div className="text-xs text-slate-400">
              Active custom rules loaded:{' '}
              <span className="font-mono font-semibold text-slate-200">{activeRuleCount}</span>
            </div>
            <button
              onClick={() => void handleHotReload('2027Q1')}
              disabled={reloading}
              className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-cyan-500 to-indigo-500 px-4 py-2 text-sm font-semibold text-white shadow-lg shadow-cyan-500/20 transition hover:from-cyan-400 hover:to-indigo-400 disabled:cursor-not-allowed disabled:opacity-60"
            >
              <Zap className={`h-4 w-4 ${reloading ? 'animate-pulse' : ''}`} />
              {reloading
                ? 'Swapping Snapshot...'
                : is2027Loaded
                  ? 'Re-sync / Hot Reload 2027Q1'
                  : 'Hot Reload 2027Q1'}
            </button>
          </div>
        </div>

        <div className="rounded-2xl border border-slate-800/80 bg-slate-900/70 p-5 backdrop-blur lg:col-span-5">
          <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wider text-slate-400">
            <Activity className="h-3.5 w-3.5 text-indigo-400" />
            Stream Audit Benchmark
          </div>
          <p className="mt-1 text-sm text-slate-400">
            Execute Polars-backed chunked evaluation across the claim Parquet stream.
          </p>

          <div className="mt-4 space-y-3">
            <div>
              <label className="mb-1.5 block text-xs font-medium text-slate-300">
                Sample Size (claim lines)
              </label>
              <input
                type="number"
                min={1000}
                max={1_000_000}
                step={1000}
                value={sampleSize}
                onChange={(e) => setSampleSize(Math.max(1, Number(e.target.value) || 0))}
                className="w-full rounded-lg border border-slate-700 bg-slate-950/80 px-3 py-2 font-mono text-sm text-slate-100 outline-none focus:border-cyan-500 focus:ring-1 focus:ring-cyan-500/40"
              />
            </div>

            <div className="flex flex-wrap gap-1.5">
              {SAMPLE_PRESETS.map((preset) => (
                <button
                  key={preset}
                  onClick={() => setSampleSize(preset)}
                  className={`rounded-md border px-2.5 py-1 font-mono text-xs transition ${
                    sampleSize === preset
                      ? 'border-cyan-500/50 bg-cyan-500/15 text-cyan-300'
                      : 'border-slate-700/80 bg-slate-800/50 text-slate-400 hover:border-slate-600 hover:text-slate-200'
                  }`}
                >
                  {preset >= 1_000_000 ? `${preset / 1_000_000}M` : `${preset / 1_000}k`}
                </button>
              ))}
            </div>

            <button
              onClick={() => void handleRunStream()}
              disabled={runningStream}
              className="mt-2 inline-flex w-full items-center justify-center gap-2 rounded-xl bg-slate-100 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-white disabled:cursor-not-allowed disabled:opacity-60"
            >
              {runningStream ? (
                <RefreshCw className="h-4 w-4 animate-spin" />
              ) : (
                <Play className="h-4 w-4 fill-current" />
              )}
              {runningStream ? 'Auditing Stream...' : 'Run Stream Audit'}
            </button>
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <KpiCard
          label="Throughput"
          value={throughput != null ? Math.round(throughput).toLocaleString() : '—'}
          unit="lines / sec"
          icon={<Gauge className="h-4 w-4 text-cyan-400" />}
          accent="cyan"
        />
        <KpiCard
          label="Elapsed Time"
          value={elapsedS != null ? elapsedS.toFixed(2) : '—'}
          unit="seconds"
          icon={<Clock className="h-4 w-4 text-indigo-400" />}
          accent="indigo"
        />
        <KpiCard
          label="Fired Edits"
          value={firedEdits != null ? firedEdits.toLocaleString() : '—'}
          unit={
            linesProcessed && firedEdits != null
              ? `${((firedEdits / linesProcessed) * 100).toFixed(2)}% hit rate`
              : 'total edits'
          }
          icon={<AlertTriangle className="h-4 w-4 text-amber-400" />}
          accent="amber"
        />
        <KpiCard
          label="Dropped Lines"
          value={droppedLines.toLocaleString()}
          unit={droppedLines === 0 ? 'Zero data loss' : 'Review reload lock'}
          icon={<ShieldCheck className="h-4 w-4 text-emerald-400" />}
          accent={droppedLines === 0 ? 'emerald' : 'amber'}
        />
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <div className="rounded-2xl border border-slate-800/80 bg-slate-900/70 p-5 lg:col-span-6">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-slate-100">
              Temporal DOS-to-Quarter Routing
            </h3>
            {linesProcessed != null && (
              <span className="font-mono text-xs text-slate-400">
                {linesProcessed.toLocaleString()} total lines
              </span>
            )}
          </div>
          <p className="mt-1 text-xs text-slate-400">
            Every claim line routes strictly to the CMS table matching its Date of Service.
          </p>

          {quarterRouting && totalRouted > 0 ? (
            <div className="mt-5 space-y-4">
              {Object.entries(quarterRouting)
                .sort(([a], [b]) => a.localeCompare(b))
                .map(([quarter, count]) => {
                  const num = Number(count || 0)
                  const pct = totalRouted > 0 ? (num / totalRouted) * 100 : 0
                  const barColor = quarter.includes('2027')
                    ? 'from-indigo-500 to-violet-400'
                    : 'from-cyan-500 to-emerald-400'
                  return (
                    <div key={quarter}>
                      <div className="mb-1.5 flex items-center justify-between text-xs">
                        <span className="font-mono font-semibold text-slate-200">{quarter}</span>
                        <span className="font-mono text-slate-400">
                          {num.toLocaleString()} ({pct.toFixed(1)}%)
                        </span>
                      </div>
                      <div className="h-3 overflow-hidden rounded-full bg-slate-800">
                        <div
                          className={`h-full rounded-full bg-gradient-to-r ${barColor} transition-all duration-500`}
                          style={{ width: `${Math.max(pct, 1.5)}%` }}
                        />
                      </div>
                    </div>
                  )
                })}

              {editBreakdown && Object.keys(editBreakdown).length > 0 && (
                <div className="mt-5 border-t border-slate-800 pt-4">
                  <div className="mb-2.5 text-xs font-medium uppercase tracking-wider text-slate-400">
                    Fired Edit Breakdown
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {Object.entries(editBreakdown).map(([editType, count]) => (
                      <div
                        key={editType}
                        className="flex items-center gap-2 rounded-lg border border-slate-800 bg-slate-950/60 px-2.5 py-1.5 text-xs"
                      >
                        <span className="font-medium text-slate-300">{editType}</span>
                        <span className="font-mono font-semibold text-amber-300">
                          {Number(count).toLocaleString()}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          ) : (
            <div className="mt-6 flex h-32 flex-col items-center justify-center rounded-xl border border-dashed border-slate-800 bg-slate-950/40 text-center">
              <Activity className="h-5 w-5 text-slate-600" />
              <p className="mt-2 text-xs text-slate-500">
                Run a stream audit to inspect temporal DOS routing metrics.
              </p>
            </div>
          )}
        </div>

        <div className="rounded-2xl border border-slate-800/80 bg-slate-900/70 p-5 lg:col-span-6">
          <div className="flex items-center gap-2">
            <History className="h-4 w-4 text-cyan-400" />
            <h3 className="text-sm font-semibold text-slate-100">Atomic Reload Event Log</h3>
          </div>
          <p className="mt-1 text-xs text-slate-400">
            Immutable snapshot swaps published during startup, hot reload, and rule publish.
          </p>

          <div className="mt-4 max-h-60 space-y-2 overflow-y-auto pr-1">
            {reloadEvents.length > 0 ? (
              reloadEvents.map((ev, idx) => (
                <div
                  key={`${ev.timestamp ?? idx}-${ev.quarter ?? idx}`}
                  className="flex items-start justify-between gap-3 rounded-xl border border-slate-800/80 bg-slate-950/60 px-3.5 py-2.5 text-xs"
                >
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono font-semibold text-cyan-300">
                        {ev.quarter ?? 'SNAPSHOT'}
                      </span>
                      {ev.snapshot_version != null && (
                        <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                          v{ev.snapshot_version}
                        </span>
                      )}
                      {ev.status && (
                        <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-medium text-emerald-300">
                          {ev.status}
                        </span>
                      )}
                    </div>
                    <p className="mt-1 truncate text-slate-400">
                      {ev.message ??
                        `Loaded ${ev.ptp_rows != null ? `${Number(ev.ptp_rows).toLocaleString()} PTP` : 'tables'}${
                          ev.mue_rows != null ? ` · ${Number(ev.mue_rows).toLocaleString()} MUE` : ''
                        }`}
                    </p>
                  </div>
                  <div className="shrink-0 text-right font-mono text-[11px] text-slate-500">
                    {ev.elapsed_ms != null
                      ? `${Number(ev.elapsed_ms).toFixed(0)}ms`
                      : ev.elapsed_s != null
                        ? `${Number(ev.elapsed_s).toFixed(2)}s`
                        : ''}
                    {ev.timestamp && <div className="mt-0.5 text-[10px]">{String(ev.timestamp).slice(11, 19)}</div>}
                  </div>
                </div>
              ))
            ) : (
              <div className="flex h-32 flex-col items-center justify-center rounded-xl border border-dashed border-slate-800 bg-slate-950/40 text-center">
                <p className="text-xs text-slate-500">
                  No reload events recorded yet. Click Hot Reload 2027Q1 to trigger an atomic swap.
                </p>
              </div>
            )}
          </div>
        </div>
      </div>

      {streamResult?.sample_edits && streamResult.sample_edits.length > 0 && (
        <div className="rounded-2xl border border-slate-800/80 bg-slate-900/70 p-5">
          <h3 className="text-sm font-semibold text-slate-100">Sample Fired Edits</h3>
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-slate-800 text-[11px] uppercase tracking-wider text-slate-400">
                  <th className="pb-2 pr-4">Rule ID</th>
                  <th className="pb-2 pr-4">Quarter</th>
                  <th className="pb-2 pr-4">Type</th>
                  <th className="pb-2 pr-4">Setting</th>
                  <th className="pb-2 pr-4">HCPCS</th>
                  <th className="pb-2">Explanation</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {streamResult.sample_edits.slice(0, 10).map((edit, i) => (
                  <tr key={`${edit.rule_id}-${i}`} className="hover:bg-slate-800/30">
                    <td className="py-2 pr-4 font-mono text-cyan-300">{edit.rule_id}</td>
                    <td className="py-2 pr-4 font-mono text-slate-300">{edit.cms_table_version}</td>
                    <td className="py-2 pr-4">
                      <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-semibold text-amber-300">
                        {edit.edit_type}
                      </span>
                    </td>
                    <td className="py-2 pr-4 text-slate-400">{edit.claim_setting}</td>
                    <td className="py-2 pr-4 font-mono text-slate-200">{edit.hcpcs_code ?? '—'}</td>
                    <td className="py-2 text-slate-300">{edit.explanation}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}

function KpiCard({
  label,
  value,
  unit,
  icon,
  accent,
}: {
  label: string
  value: string
  unit: string
  icon: React.ReactNode
  accent: 'cyan' | 'indigo' | 'amber' | 'emerald'
}) {
  const ring = {
    cyan: 'border-cyan-500/20 bg-cyan-500/5',
    indigo: 'border-indigo-500/20 bg-indigo-500/5',
    amber: 'border-amber-500/20 bg-amber-500/5',
    emerald: 'border-emerald-500/20 bg-emerald-500/5',
  }[accent]

  return (
    <div className="rounded-2xl border border-slate-800/80 bg-slate-900/70 p-4 backdrop-blur">
      <div className="flex items-center justify-between">
        <span className="text-xs font-medium uppercase tracking-wider text-slate-400">{label}</span>
        <span className={`rounded-lg border p-1.5 ${ring}`}>{icon}</span>
      </div>
      <div className="mt-3 font-mono text-2xl font-bold tracking-tight text-slate-100">{value}</div>
      <div className="mt-1 text-xs text-slate-400">{unit}</div>
    </div>
  )
}
