import { useEffect, useState } from 'react'
import {
  AlertTriangle,
  CheckCircle2,
  Code2,
  FlaskConical,
  GitCompare,
  History,
  RotateCcw,
  Save,
  Send,
  ShieldAlert,
  Sparkles,
  Wand2,
} from 'lucide-react'
import { api } from '../api'
import type {
  ConflictReport,
  CustomRuleSpec,
  RuleDiffResponse,
  RuleVersionRecord,
  SimulationReport,
} from '../types'

interface Props {
  onRulesChanged: () => Promise<void>
}

const NL_EXAMPLES = [
  'Disallow billing 99214 with 99213 on the same date of service for practitioner claims unless modifier 25 is present.',
  'Limit HCPCS 93000 to maximum 2 units per beneficiary per date of service in practitioner setting.',
  'Require modifier 26 on code 71046 for hospital outpatient claims.',
  'Exclude HCPCS G0438 for practitioner setting.',
]

export function RuleStudioView({ onRulesChanged }: Props) {
  const [nlPrompt, setNlPrompt] = useState(NL_EXAMPLES[0])
  const [backendBadge, setBackendBadge] = useState<string | null>(null)
  const [dslText, setDslText] = useState('')
  const [jsonError, setJsonError] = useState<string | null>(null)

  const [conflictReport, setConflictReport] = useState<ConflictReport | null>(null)
  const [simReport, setSimReport] = useState<SimulationReport | null>(null)
  const [simSampleSize, setSimSampleSize] = useState(50_000)

  const [rules, setRules] = useState<RuleVersionRecord[]>([])
  const [selectedRuleId, setSelectedRuleId] = useState<string | null>(null)
  const [history, setHistory] = useState<RuleVersionRecord[]>([])
  const [diffV1, setDiffV1] = useState<number>(1)
  const [diffV2, setDiffV2] = useState<number>(2)
  const [diffResult, setDiffResult] = useState<RuleDiffResponse | null>(null)

  const [busyAction, setBusyAction] = useState<string | null>(null)
  const [notice, setNotice] = useState<{ type: 'success' | 'error'; text: string } | null>(null)

  async function loadRules() {
    try {
      const res = await api.listRules()
      const list = Array.isArray(res) ? res : res.rules ?? []
      setRules(list)
    } catch {
      // Backend might not be running yet
    }
  }

  useEffect(() => {
    void loadRules()
  }, [])

  function parseCurrentDsl(): CustomRuleSpec | null {
    try {
      const parsed = JSON.parse(dslText) as CustomRuleSpec
      setJsonError(null)
      return parsed
    } catch (err) {
      setJsonError(err instanceof Error ? err.message : 'Invalid JSON')
      return null
    }
  }

  async function handleCompile() {
    if (!nlPrompt.trim()) return
    setBusyAction('compile')
    setNotice(null)
    try {
      const res = await api.compileRule(nlPrompt.trim())
      const spec = res.dsl ?? res.rule ?? res
      setBackendBadge(res.compiler_backend ?? res.backend ?? 'deterministic_fallback')
      setDslText(JSON.stringify(spec, null, 2))
      setJsonError(null)
      setConflictReport(null)
      setSimReport(null)
      setNotice({
        type: 'success',
        text: `Compiled to canonical Rule DSL via ${res.compiler_backend ?? res.backend ?? 'compiler'}.`,
      })
    } catch (err) {
      setNotice({
        type: 'error',
        text: err instanceof Error ? err.message : 'Rule compilation failed',
      })
    } finally {
      setBusyAction(null)
    }
  }

  async function handleCheckConflicts() {
    const spec = parseCurrentDsl()
    if (!spec) return
    setBusyAction('conflict')
    setNotice(null)
    try {
      const report = await api.checkConflicts(spec)
      setConflictReport(report)
    } catch (err) {
      setNotice({
        type: 'error',
        text: err instanceof Error ? err.message : 'Conflict check failed',
      })
    } finally {
      setBusyAction(null)
    }
  }

  async function handleSimulate() {
    const spec = parseCurrentDsl()
    if (!spec) return
    setBusyAction('simulate')
    setNotice(null)
    try {
      const report = await api.simulateRule(spec, simSampleSize)
      setSimReport(report)
    } catch (err) {
      setNotice({
        type: 'error',
        text: err instanceof Error ? err.message : 'Simulation failed',
      })
    } finally {
      setBusyAction(null)
    }
  }

  async function handleSaveAndPublish(publishNow: boolean) {
    const spec = parseCurrentDsl()
    if (!spec) return
    setBusyAction(publishNow ? 'publish' : 'save')
    setNotice(null)
    try {
      const created = await api.createRule(
        spec,
        publishNow ? 'Created & published via Rule Studio' : 'Saved draft via Rule Studio',
      )
      const ruleId = created.rule_id ?? spec.rule_id
      if (publishNow && ruleId) {
        await api.publishRule(ruleId, created.version)
      }
      await loadRules()
      await onRulesChanged()
      if (ruleId) {
        setSelectedRuleId(ruleId)
        await fetchHistory(ruleId)
      }
      setNotice({
        type: 'success',
        text: publishNow
          ? `Rule ${ruleId} published and atomically swapped into live engine.`
          : `Immutable version saved for rule ${ruleId}.`,
      })
    } catch (err) {
      setNotice({
        type: 'error',
        text: err instanceof Error ? err.message : 'Failed to save rule',
      })
    } finally {
      setBusyAction(null)
    }
  }

  async function fetchHistory(ruleId: string) {
    setSelectedRuleId(ruleId)
    setDiffResult(null)
    try {
      const res = await api.getRuleHistory(ruleId)
      const list = Array.isArray(res) ? res : res.history ?? []
      setHistory(list)
      if (list.length >= 2) {
        setDiffV1(list[list.length - 2].version)
        setDiffV2(list[list.length - 1].version)
      } else if (list.length === 1) {
        setDiffV1(list[0].version)
        setDiffV2(list[0].version)
      }
    } catch (err) {
      setNotice({
        type: 'error',
        text: err instanceof Error ? err.message : 'Failed to load rule history',
      })
    }
  }

  async function handleDiff() {
    if (!selectedRuleId) return
    setBusyAction('diff')
    try {
      const res = await api.diffRuleVersions(selectedRuleId, diffV1, diffV2)
      setDiffResult(res)
    } catch (err) {
      setNotice({
        type: 'error',
        text: err instanceof Error ? err.message : 'Failed to diff versions',
      })
    } finally {
      setBusyAction(null)
    }
  }

  async function handleRollback(ruleId: string, version: number) {
    setBusyAction(`rollback-${version}`)
    setNotice(null)
    try {
      await api.rollbackRule(ruleId, version)
      await loadRules()
      await fetchHistory(ruleId)
      await onRulesChanged()
      setNotice({
        type: 'success',
        text: `Rolled back ${ruleId} to v${version} (new immutable snapshot activated).`,
      })
    } catch (err) {
      setNotice({
        type: 'error',
        text: err instanceof Error ? err.message : 'Rollback failed',
      })
    } finally {
      setBusyAction(null)
    }
  }

  async function handlePublishExisting(ruleId: string, version?: number) {
    setBusyAction(`pub-${ruleId}-${version ?? 'latest'}`)
    setNotice(null)
    try {
      await api.publishRule(ruleId, version)
      await loadRules()
      await fetchHistory(ruleId)
      await onRulesChanged()
      setNotice({
        type: 'success',
        text: `Published ${ruleId}${version != null ? ` v${version}` : ''} to live engine.`,
      })
    } catch (err) {
      setNotice({
        type: 'error',
        text: err instanceof Error ? err.message : 'Publish failed',
      })
    } finally {
      setBusyAction(null)
    }
  }

  const conflicts = conflictReport?.conflicts ?? []
  const duplicates = conflictReport?.duplicates ?? []
  const totalIssues = conflicts.length + duplicates.length
  const hasConflicts = conflictReport?.has_conflicts ?? totalIssues > 0

  const beforeCount =
    simReport?.before_edit_count ?? simReport?.before_count ?? simReport?.before_edits ?? null
  const afterCount =
    simReport?.after_edit_count ?? simReport?.after_count ?? simReport?.after_edits ?? null
  const deltaPct = simReport?.delta_pct ?? null
  const deltaAbs =
    simReport?.delta_count ??
    simReport?.delta ??
    (beforeCount != null && afterCount != null ? afterCount - beforeCount : null)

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

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <div className="space-y-5 lg:col-span-7">
          <div className="rounded-2xl border border-slate-800/80 bg-slate-900/70 p-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
                <Sparkles className="h-4 w-4 text-cyan-400" />
                Natural Language Rule Compiler
              </div>
              {backendBadge && (
                <span className="rounded-full border border-indigo-500/40 bg-indigo-500/15 px-2.5 py-0.5 font-mono text-[11px] font-medium text-indigo-300">
                  backend: {backendBadge}
                </span>
              )}
            </div>

            <textarea
              rows={3}
              value={nlPrompt}
              onChange={(e) => setNlPrompt(e.target.value)}
              placeholder="Describe a clinical billing edit rule in plain English..."
              className="mt-3 w-full rounded-xl border border-slate-700 bg-slate-950/80 p-3 text-sm text-slate-100 placeholder-slate-500 outline-none focus:border-cyan-500 focus:ring-1 focus:ring-cyan-500/40"
            />

            <div className="mt-2.5 flex flex-wrap gap-1.5">
              {NL_EXAMPLES.map((ex, idx) => (
                <button
                  key={idx}
                  onClick={() => setNlPrompt(ex)}
                  className="rounded-md border border-slate-800 bg-slate-800/50 px-2 py-1 text-[11px] text-slate-400 transition hover:border-slate-700 hover:text-slate-200"
                >
                  Example {idx + 1}
                </button>
              ))}
            </div>

            <div className="mt-4 flex justify-end">
              <button
                onClick={() => void handleCompile()}
                disabled={busyAction !== null}
                className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-cyan-500 to-indigo-500 px-4 py-2 text-sm font-semibold text-white shadow-lg shadow-cyan-500/20 transition hover:from-cyan-400 hover:to-indigo-400 disabled:opacity-60"
              >
                <Wand2 className="h-4 w-4" />
                {busyAction === 'compile' ? 'Compiling...' : 'Compile to DSL'}
              </button>
            </div>
          </div>

          <div className="rounded-2xl border border-slate-800/80 bg-slate-900/70 p-5">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
                <Code2 className="h-4 w-4 text-emerald-400" />
                Structured Rule DSL
              </div>
              <button
                onClick={() => {
                  const parsed = parseCurrentDsl()
                  if (parsed) setDslText(JSON.stringify(parsed, null, 2))
                }}
                className="text-xs text-slate-400 transition hover:text-slate-200"
              >
                Format JSON
              </button>
            </div>

            <textarea
              rows={11}
              value={dslText}
              onChange={(e) => {
                setDslText(e.target.value)
                setJsonError(null)
              }}
              placeholder='Click "Compile to DSL" above or paste a canonical CustomRuleSpec JSON here...'
              className="mt-3 w-full rounded-xl border border-slate-700 bg-slate-950/90 p-3 font-mono text-xs leading-relaxed text-emerald-200/90 placeholder-slate-600 outline-none focus:border-cyan-500"
              spellCheck={false}
            />
            {jsonError && <p className="mt-1.5 text-xs text-rose-400">JSON Error: {jsonError}</p>}

            <div className="mt-4 flex flex-wrap items-center gap-2.5">
              <button
                onClick={() => void handleCheckConflicts()}
                disabled={!dslText || busyAction !== null}
                className="inline-flex items-center gap-1.5 rounded-xl border border-amber-500/40 bg-amber-500/10 px-3.5 py-2 text-xs font-semibold text-amber-200 transition hover:bg-amber-500/20 disabled:opacity-50"
              >
                <ShieldAlert className="h-3.5 w-3.5" />
                {busyAction === 'conflict' ? 'Checking...' : 'Check Conflicts'}
              </button>

              <div className="flex items-center gap-1.5">
                <select
                  value={simSampleSize}
                  onChange={(e) => setSimSampleSize(Number(e.target.value))}
                  className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-2 font-mono text-xs text-slate-300 outline-none"
                >
                  <option value={10_000}>10k slice</option>
                  <option value={50_000}>50k slice</option>
                  <option value={100_000}>100k slice</option>
                </select>
                <button
                  onClick={() => void handleSimulate()}
                  disabled={!dslText || busyAction !== null}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-indigo-500/40 bg-indigo-500/10 px-3.5 py-2 text-xs font-semibold text-indigo-200 transition hover:bg-indigo-500/20 disabled:opacity-50"
                >
                  <FlaskConical className="h-3.5 w-3.5" />
                  {busyAction === 'simulate' ? 'Simulating...' : 'Simulate Impact'}
                </button>
              </div>

              <div className="ml-auto flex items-center gap-2">
                <button
                  onClick={() => void handleSaveAndPublish(false)}
                  disabled={!dslText || busyAction !== null}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-800 px-3.5 py-2 text-xs font-semibold text-slate-200 transition hover:bg-slate-700 disabled:opacity-50"
                >
                  <Save className="h-3.5 w-3.5" />
                  Save Draft
                </button>
                <button
                  onClick={() => void handleSaveAndPublish(true)}
                  disabled={!dslText || busyAction !== null}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-500 px-3.5 py-2 text-xs font-semibold text-slate-950 transition hover:bg-emerald-400 disabled:opacity-50"
                >
                  <Send className="h-3.5 w-3.5" />
                  {busyAction === 'publish' ? 'Publishing...' : 'Publish Rule'}
                </button>
              </div>
            </div>
          </div>
        </div>

        <div className="space-y-5 lg:col-span-5">
          <div className="rounded-2xl border border-slate-800/80 bg-slate-900/70 p-5">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
                <ShieldAlert className="h-4 w-4 text-amber-400" />
                Deterministic Conflict Check
              </div>
              {conflictReport && (
                <span
                  className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                    hasConflicts
                      ? 'bg-rose-500/15 text-rose-300'
                      : 'bg-emerald-500/15 text-emerald-300'
                  }`}
                >
                  {hasConflicts ? `${totalIssues || 'Conflicts'} found` : 'Clean'}
                </span>
              )}
            </div>

            {conflictReport ? (
              <div className="mt-3 space-y-2.5 text-xs">
                {conflictReport.summary && (
                  <p className="text-slate-300">{conflictReport.summary}</p>
                )}
                {!hasConflicts && (
                  <div className="flex items-center gap-2 rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-3 text-emerald-200">
                    <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" />
                    No duplicates or contradictions found against active custom rules or CMS NCCI tables.
                  </div>
                )}
                {[...duplicates, ...conflicts].map((c, idx) => (
                  <div
                    key={idx}
                    className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-rose-100"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-[11px] font-semibold uppercase text-rose-300">
                        {c.conflict_type ?? c.type ?? 'CONFLICT'}
                      </span>
                      {c.source && (
                        <span className="rounded bg-slate-900/70 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                          {c.source}
                        </span>
                      )}
                    </div>
                    <p className="mt-1 text-slate-200">{c.message ?? c.description ?? JSON.stringify(c)}</p>
                  </div>
                ))}
              </div>
            ) : (
              <p className="mt-3 text-xs text-slate-500">
                Checks candidate rule DSL against both active custom rules and loaded CMS NCCI PTP/MUE tables.
              </p>
            )}
          </div>

          <div className="rounded-2xl border border-slate-800/80 bg-slate-900/70 p-5">
            <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
              <FlaskConical className="h-4 w-4 text-indigo-400" />
              Dry-Run Impact Simulation
            </div>

            {simReport ? (
              <div className="mt-3 space-y-4">
                <div className="grid grid-cols-3 gap-2">
                  <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
                    <div className="text-[10px] uppercase text-slate-500">Before</div>
                    <div className="mt-1 font-mono text-lg font-bold text-slate-200">
                      {beforeCount != null ? beforeCount.toLocaleString() : '—'}
                    </div>
                  </div>
                  <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
                    <div className="text-[10px] uppercase text-slate-500">After</div>
                    <div className="mt-1 font-mono text-lg font-bold text-cyan-300">
                      {afterCount != null ? afterCount.toLocaleString() : '—'}
                    </div>
                  </div>
                  <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
                    <div className="text-[10px] uppercase text-slate-500">Delta</div>
                    <div
                      className={`mt-1 font-mono text-lg font-bold ${
                        (deltaAbs ?? 0) > 0
                          ? 'text-amber-300'
                          : (deltaAbs ?? 0) < 0
                            ? 'text-emerald-300'
                            : 'text-slate-300'
                      }`}
                    >
                      {deltaPct != null
                        ? `${deltaPct >= 0 ? '+' : ''}${deltaPct.toFixed(1)}%`
                        : deltaAbs != null
                          ? `${deltaAbs >= 0 ? '+' : ''}${deltaAbs}`
                          : '—'}
                    </div>
                  </div>
                </div>

                {simReport.top_affected_codes && simReport.top_affected_codes.length > 0 && (
                  <div>
                    <div className="mb-2 text-[11px] font-medium uppercase tracking-wider text-slate-400">
                      Top Affected Codes
                    </div>
                    <div className="space-y-1.5">
                      {simReport.top_affected_codes.slice(0, 5).map((item, idx) => (
                        <div
                          key={idx}
                          className="flex items-center justify-between rounded-lg bg-slate-950/60 px-2.5 py-1.5 text-xs"
                        >
                          <span className="font-mono text-slate-200">
                            {item.hcpcs_code ?? item.code}
                          </span>
                          <span className="font-mono text-amber-300">
                            {item.delta != null ? (item.delta >= 0 ? `+${item.delta}` : item.delta) : item.count}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            ) : (
              <p className="mt-3 text-xs text-slate-500">
                Run a shadow dry-run on historical claim lines to measure before/after edit delta before publishing.
              </p>
            )}
          </div>
        </div>
      </div>

      <div className="rounded-2xl border border-slate-800/80 bg-slate-900/70 p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
            <History className="h-4 w-4 text-cyan-400" />
            Immutable Rule Registry &amp; Version History
          </div>
          <span className="text-xs text-slate-400">
            {rules.length} rule{rules.length === 1 ? '' : 's'} registered
          </span>
        </div>

        <div className="mt-4 overflow-x-auto">
          {rules.length > 0 ? (
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-slate-800 text-[11px] uppercase tracking-wider text-slate-400">
                  <th className="pb-2 pr-4">Rule ID</th>
                  <th className="pb-2 pr-4">Type</th>
                  <th className="pb-2 pr-4">Version</th>
                  <th className="pb-2 pr-4">Status</th>
                  <th className="pb-2 pr-4">Description</th>
                  <th className="pb-2 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {rules.map((r) => {
                  const spec = r.spec ?? r.rule_spec ?? r.dsl
                  const active =
                    r.is_active ?? r.active ?? (r.status === 'active' || r.status === 'published')
                  return (
                    <tr
                      key={`${r.rule_id}-${r.version}`}
                      className={`hover:bg-slate-800/40 ${selectedRuleId === r.rule_id ? 'bg-slate-800/40' : ''}`}
                    >
                      <td className="py-2.5 pr-4 font-mono font-semibold text-cyan-300">
                        {r.rule_id}
                      </td>
                      <td className="py-2.5 pr-4 font-mono text-slate-300">
                        {r.rule_type ?? spec?.rule_type ?? '—'}
                      </td>
                      <td className="py-2.5 pr-4 font-mono text-slate-200">v{r.version}</td>
                      <td className="py-2.5 pr-4">
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${
                            active
                              ? 'bg-emerald-500/15 text-emerald-300'
                              : 'bg-slate-700/60 text-slate-300'
                          }`}
                        >
                          {r.status ?? (active ? 'active' : 'draft')}
                        </span>
                      </td>
                      <td className="max-w-xs truncate py-2.5 pr-4 text-slate-400">
                        {r.description ?? spec?.description ?? r.natural_language ?? '—'}
                      </td>
                      <td className="py-2.5 text-right">
                        <div className="inline-flex items-center gap-1.5">
                          <button
                            onClick={() => void fetchHistory(r.rule_id)}
                            className="rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1 text-[11px] font-medium text-slate-200 hover:bg-slate-700"
                          >
                            History / Diff
                          </button>
                          {!active && (
                            <button
                              onClick={() => void handlePublishExisting(r.rule_id, r.version)}
                              className="rounded-lg bg-emerald-500/20 px-2.5 py-1 text-[11px] font-medium text-emerald-300 hover:bg-emerald-500/30"
                            >
                              Publish
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          ) : (
            <div className="rounded-xl border border-dashed border-slate-800 bg-slate-950/40 p-6 text-center text-xs text-slate-500">
              No custom rules saved yet. Compile a rule above and click Save Draft or Publish Rule.
            </div>
          )}
        </div>

        {selectedRuleId && history.length > 0 && (
          <div className="mt-5 rounded-xl border border-slate-800 bg-slate-950/70 p-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="text-xs font-semibold text-slate-200">
                History for <span className="font-mono text-cyan-300">{selectedRuleId}</span>
              </div>
              <div className="flex items-center gap-2 text-xs">
                <select
                  value={diffV1}
                  onChange={(e) => setDiffV1(Number(e.target.value))}
                  className="rounded border border-slate-700 bg-slate-900 px-2 py-1 font-mono text-slate-200"
                >
                  {history.map((h) => (
                    <option key={h.version} value={h.version}>
                      v{h.version}
                    </option>
                  ))}
                </select>
                <span className="text-slate-500">vs</span>
                <select
                  value={diffV2}
                  onChange={(e) => setDiffV2(Number(e.target.value))}
                  className="rounded border border-slate-700 bg-slate-900 px-2 py-1 font-mono text-slate-200"
                >
                  {history.map((h) => (
                    <option key={h.version} value={h.version}>
                      v{h.version}
                    </option>
                  ))}
                </select>
                <button
                  onClick={() => void handleDiff()}
                  className="inline-flex items-center gap-1 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-2.5 py-1 text-indigo-200 hover:bg-indigo-500/25"
                >
                  <GitCompare className="h-3.5 w-3.5" />
                  Diff
                </button>
              </div>
            </div>

            <div className="mt-3 space-y-1.5">
              {history.map((h) => (
                <div
                  key={h.version}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800/80 bg-slate-900/60 px-3 py-2 text-xs"
                >
                  <div className="flex items-center gap-2.5">
                    <span className="font-mono font-semibold text-slate-200">v{h.version}</span>
                    <span className="text-slate-400">{h.change_note ?? h.status ?? 'Immutable snapshot'}</span>
                    {h.created_at && (
                      <span className="font-mono text-[10px] text-slate-500">
                        {String(h.created_at).slice(0, 19).replace('T', ' ')}
                      </span>
                    )}
                  </div>
                  <button
                    onClick={() => void handleRollback(selectedRuleId, h.version)}
                    disabled={busyAction === `rollback-${h.version}`}
                    className="inline-flex items-center gap-1 rounded-lg border border-amber-500/30 bg-amber-500/10 px-2 py-1 text-[11px] font-medium text-amber-300 hover:bg-amber-500/20"
                  >
                    <RotateCcw className="h-3 w-3" />
                    Rollback to v{h.version}
                  </button>
                </div>
              ))}
            </div>

            {diffResult && (
              <pre className="mt-3 max-h-56 overflow-auto rounded-lg border border-slate-800 bg-slate-950 p-3 font-mono text-[11px] text-cyan-200">
                {JSON.stringify(diffResult, null, 2)}
              </pre>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
