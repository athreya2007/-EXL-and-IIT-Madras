import { useEffect, useRef, useState } from 'react'
import { Check, Plus, RefreshCw, Sparkles, X, Zap } from 'lucide-react'
import { api } from './api'
import type {
  ClaimLineInput,
  ClaimSetting,
  ConflictReport,
  CustomRuleSpec,
  FiredEdit,
  InvestigateResponse,
  SimulationReport,
  StreamRunResponse,
} from './types'

type InputMode = 'claim' | 'rule'

interface LineRow {
  code: string
  mod: string
  units: number
}

const DEFAULT_DOS = '2026-11-12'

const SETTINGS: Array<{ value: ClaimSetting; label: string }> = [
  { value: 'practitioner', label: 'Practitioner' },
  { value: 'hospital', label: 'Hospital' },
  { value: 'dme', label: 'DME' },
]

function isoToDosInt(iso: string): number {
  const digits = iso.replace(/\D/g, '')
  if (digits.length === 8) return Number(digits)
  return 20261112
}

function normalizeCode(raw: string): string {
  const cleaned = raw.trim().toUpperCase().replace(/[^A-Z0-9]/g, '')
  if (!cleaned) return ''
  return cleaned.length < 5 ? cleaned.padStart(5, '0') : cleaned.slice(0, 5)
}

function normalizeMods(raw: string): string[] {
  return raw
    .split(/[\s,;]+/)
    .map((m) => m.trim().toUpperCase())
    .filter(Boolean)
}

function normalizeRuleSpec(
  rawRule: Record<string, unknown>,
  sourceText: string,
  backend?: string,
): CustomRuleSpec {
  const ruleType = String(rawRule.rule_type ?? 'MUE_LIMIT').toUpperCase()
  const setting = String(rawRule.setting ?? rawRule.claim_setting ?? 'practitioner').toLowerCase()
  const col1 = rawRule.col1_code ?? rawRule.hcpcs_code ?? ''
  const col2 = rawRule.col2_code ?? ''
  const generatedId =
    typeof rawRule.rule_id === 'string' && rawRule.rule_id.trim()
      ? rawRule.rule_id.trim()
      : `CUST-${ruleType.split('_')[0]}-${Math.floor(1000 + Math.random() * 9000)}`

  return {
    rule_id: generatedId,
    name: String(rawRule.name ?? sourceText.slice(0, 60)),
    status: String(rawRule.status ?? 'DRAFT'),
    rule_type: ruleType,
    setting,
    effective_date: Number(rawRule.effective_date ?? 20261001),
    deletion_date: Number(rawRule.deletion_date ?? 99991231),
    col1_code: col1 ? String(col1).toUpperCase() : '',
    col2_code: col2 ? String(col2).toUpperCase() : '',
    modifier_indicator:
      rawRule.modifier_indicator !== undefined && rawRule.modifier_indicator !== null
        ? Number(rawRule.modifier_indicator)
        : 0,
    mue_value:
      rawRule.mue_value !== undefined && rawRule.mue_value !== null
        ? Number(rawRule.mue_value)
        : 0,
    mai: rawRule.mai !== undefined && rawRule.mai !== null ? Number(rawRule.mai) : 1,
    required_modifiers: Array.isArray(rawRule.required_modifiers)
      ? rawRule.required_modifiers.map((m) => String(m).toUpperCase())
      : [],
    action: String(rawRule.action ?? 'DENY'),
    description: String(rawRule.description ?? sourceText),
    rationale: String(rawRule.rationale ?? ''),
    source_text: sourceText,
    compiler_backend: backend ?? String(rawRule.compiler_backend ?? 'deterministic_fallback'),
  }
}

export function App() {
  // Engine status & floating top pill bar
  const [loadedQuarters, setLoadedQuarters] = useState<string[]>(['2026Q4'])
  const [reloadingQ1, setReloadingQ1] = useState(false)
  const [streaming1M, setStreaming1M] = useState(false)
  const [streamSummary, setStreamSummary] = useState<StreamRunResponse | null>(null)
  const [topError, setTopError] = useState<string | null>(null)
  const pollRef = useRef<number | null>(null)

  // Input state
  const [mode, setMode] = useState<InputMode>('claim')
  const [dosIso, setDosIso] = useState<string>(DEFAULT_DOS)
  const [setting, setSetting] = useState<ClaimSetting>('practitioner')
  const [rows, setRows] = useState<LineRow[]>([
    { code: '99214', mod: '25', units: 1 },
    { code: '93000', mod: '59', units: 1 },
  ])
  const [temporalHint, setTemporalHint] = useState(false)
  const [ruleText, setRuleText] = useState('')

  // Output state — Claim Check
  const [checking, setChecking] = useState(false)
  const [hasChecked, setHasChecked] = useState(false)
  const [firedEdits, setFiredEdits] = useState<FiredEdit[]>([])
  const [lastClaimLines, setLastClaimLines] = useState<ClaimLineInput[]>([])
  const [quartersUsed, setQuartersUsed] = useState<string[]>([])
  const [outputError, setOutputError] = useState<string | null>(null)

  // Output state — New Rule
  const [compiling, setCompiling] = useState(false)
  const [compiledRule, setCompiledRule] = useState<CustomRuleSpec | null>(null)
  const [compilerBackend, setCompilerBackend] = useState<string>('')
  const [conflictReport, setConflictReport] = useState<ConflictReport | null>(null)
  const [simulating, setSimulating] = useState(false)
  const [simReport, setSimReport] = useState<SimulationReport | null>(null)
  const [publishing, setPublishing] = useState(false)
  const [publishedInfo, setPublishedInfo] = useState<string | null>(null)

  // On-demand AI Agent panel (strictly idle until clicked)
  const [aiLoading, setAiLoading] = useState(false)
  const [aiOpen, setAiOpen] = useState(false)
  const [aiResult, setAiResult] = useState<InvestigateResponse | null>(null)
  const [aiError, setAiError] = useState<string | null>(null)

  const hasQ1 = loadedQuarters.includes('2027Q1')

  async function refreshStatus(): Promise<string[]> {
    try {
      const s = await api.getStatus()
      const q = (s.loaded_quarters ?? s.active_quarters ?? ['2026Q4']).map(String)
      setLoadedQuarters(q)
      return q
    } catch {
      return loadedQuarters
    }
  }

  useEffect(() => {
    void refreshStatus()
    return () => {
      if (pollRef.current !== null) window.clearInterval(pollRef.current)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  function resetOutputs() {
    setHasChecked(false)
    setFiredEdits([])
    setLastClaimLines([])
    setQuartersUsed([])
    setOutputError(null)
    setCompiledRule(null)
    setCompilerBackend('')
    setConflictReport(null)
    setSimReport(null)
    setPublishedInfo(null)
    setAiOpen(false)
    setAiResult(null)
    setAiError(null)
  }

  function handleClear() {
    setMode('claim')
    setDosIso(DEFAULT_DOS)
    setSetting('practitioner')
    setRows([
      { code: '99214', mod: '25', units: 1 },
      { code: '93000', mod: '59', units: 1 },
    ])
    setTemporalHint(false)
    setRuleText('')
    resetOutputs()
  }

  // Top Pill Bar actions
  async function handleHotReloadQ1() {
    if (reloadingQ1 || hasQ1) return
    setReloadingQ1(true)
    setTopError(null)
    try {
      const res = await api.hotReloadQuarter('2027Q1')
      const immediateQuarters = Array.isArray(res.loaded_quarters)
        ? res.loaded_quarters.map(String)
        : []
      if (immediateQuarters.includes('2027Q1')) {
        setLoadedQuarters(immediateQuarters)
        setReloadingQ1(false)
        return
      }
      // Poll until background Polars reload finishes atomic swap
      if (pollRef.current !== null) window.clearInterval(pollRef.current)
      pollRef.current = window.setInterval(async () => {
        const q = await refreshStatus()
        if (q.includes('2027Q1')) {
          if (pollRef.current !== null) {
            window.clearInterval(pollRef.current)
            pollRef.current = null
          }
          setReloadingQ1(false)
        }
      }, 1200)
    } catch (err) {
      setTopError(err instanceof Error ? err.message : 'Hot reload failed')
      setReloadingQ1(false)
    }
  }

  async function handleRun1MStream() {
    if (streaming1M) return
    setStreaming1M(true)
    setTopError(null)
    try {
      const res = await api.runStreamAudit(1_000_000)
      setStreamSummary(res)
    } catch (err) {
      setTopError(err instanceof Error ? err.message : '1M stream test failed')
    } finally {
      setStreaming1M(false)
    }
  }

  // 5 Sample Input Chips (seeded from real active CMS rows in data/processed/ncci/)
  function applySample(
    sample: 'ptp_hard' | 'mod59_bypass' | 'mue_daily' | 'temporal' | 'custom_rule',
  ) {
    resetOutputs()
    setTemporalHint(false)
    if (sample === 'ptp_hard') {
      setMode('claim')
      setDosIso('2026-11-12')
      setSetting('practitioner')
      setRows([
        { code: '0002M', mod: '', units: 1 },
        { code: '80048', mod: '59', units: 1 },
      ])
    } else if (sample === 'mod59_bypass') {
      setMode('claim')
      setDosIso('2026-11-12')
      setSetting('practitioner')
      setRows([
        { code: '0001U', mod: '', units: 1 },
        { code: '0030U', mod: '59', units: 1 },
      ])
    } else if (sample === 'mue_daily') {
      setMode('claim')
      setDosIso('2026-11-12')
      setSetting('practitioner')
      setRows([
        { code: '0002A', mod: '', units: 2 },
        { code: '0002A', mod: '', units: 2 },
      ])
    } else if (sample === 'temporal') {
      setMode('claim')
      setDosIso('2026-11-12')
      setSetting('practitioner')
      setRows([
        { code: '49592', mod: '', units: 1 },
        { code: '49591', mod: '', units: 1 },
      ])
      setTemporalHint(true)
    } else if (sample === 'custom_rule') {
      setMode('rule')
      setRuleText('Cap CPT 93000 at 2 units per day for practitioner claims')
    }
  }

  function updateRow(index: number, patch: Partial<LineRow>) {
    setRows((prev) => prev.map((r, i) => (i === index ? { ...r, ...patch } : r)))
  }

  function addRow() {
    setRows((prev) => [...prev, { code: '', mod: '', units: 1 }])
  }

  function removeRow(index: number) {
    setRows((prev) => (prev.length <= 1 ? prev : prev.filter((_, i) => i !== index)))
  }

  // Primary CTA — Claim Check (pure deterministic Tier 1)
  async function handleRunCheck() {
    const validRows = rows.filter((r) => r.code.trim().length > 0)
    if (validRows.length === 0) {
      setOutputError('Enter at least one CPT/HCPCS code.')
      return
    }

    setChecking(true)
    setOutputError(null)
    setAiOpen(false)
    setAiResult(null)
    setAiError(null)

    const dos = isoToDosInt(dosIso)
    const claimLines: ClaimLineInput[] = validRows.map((r, idx) => ({
      line_id: `L${idx + 1}`,
      beneficiary_id: 'BENE-1001',
      provider_id: 'PROV-9001',
      claim_id: 'CLM-DEMO-001',
      dos,
      claim_setting: setting,
      hcpcs_code: normalizeCode(r.code),
      units: Math.max(1, Number(r.units) || 1),
      modifiers: normalizeMods(r.mod),
    }))

    try {
      const res = await api.evaluateClaims(claimLines)
      setFiredEdits(res.fired_edits ?? [])
      setLastClaimLines(claimLines)
      setQuartersUsed(res.quarters_used ?? [dos >= 20270101 ? '2027Q1' : '2026Q4'])
      setHasChecked(true)
    } catch (err) {
      setOutputError(err instanceof Error ? err.message : 'Claim evaluation failed.')
    } finally {
      setChecking(false)
    }
  }

  // Primary CTA — Compile Rule (calls Gemini NL->DSL + conflict check)
  async function handleCompileRule() {
    const text = ruleText.trim()
    if (!text) {
      setOutputError('Enter a plain-English rule to compile.')
      return
    }

    setCompiling(true)
    setOutputError(null)
    setConflictReport(null)
    setSimReport(null)
    setPublishedInfo(null)
    setAiOpen(false)
    setAiResult(null)

    try {
      const res = await api.compileRule(text)
      const rawRule = (res.spec ?? res.dsl ?? res.rule ?? res) as unknown as Record<string, unknown>
      const backend = String(res.backend ?? 'deterministic_fallback')
      const spec = normalizeRuleSpec(rawRule, text, backend)
      setCompiledRule(spec)
      setCompilerBackend(backend)

      try {
        const conflict = await api.checkConflicts(spec)
        setConflictReport(conflict)
      } catch {
        // Non-blocking
      }
    } catch (err) {
      setOutputError(err instanceof Error ? err.message : 'Rule compilation failed.')
    } finally {
      setCompiling(false)
    }
  }

  async function handleSimulateRule() {
    if (!compiledRule) return
    setSimulating(true)
    setOutputError(null)
    try {
      const report = await api.simulateRule(compiledRule, 50_000)
      setSimReport(report)
    } catch (err) {
      setOutputError(err instanceof Error ? err.message : 'Simulation failed.')
    } finally {
      setSimulating(false)
    }
  }

  async function handlePublishRule() {
    if (!compiledRule) return
    setPublishing(true)
    setOutputError(null)
    try {
      await api.createRule(compiledRule, 'Created via Claims Auditor')
      await api.publishRule(compiledRule.rule_id)
      setPublishedInfo(`Published ${compiledRule.rule_id} live to Tier 1 engine.`)
    } catch (err) {
      setOutputError(err instanceof Error ? err.message : 'Publish failed.')
    } finally {
      setPublishing(false)
    }
  }

  // Strictly on-demand AI Agent button
  async function handleAskAiAgent() {
    setAiOpen(true)
    setAiLoading(true)
    setAiError(null)
    setAiResult(null)

    try {
      let encounterLines = lastClaimLines
      if (encounterLines.length === 0) {
        const dos = isoToDosInt(dosIso)
        encounterLines = rows
          .filter((r) => r.code.trim().length > 0)
          .map((r, idx) => ({
            line_id: `L${idx + 1}`,
            beneficiary_id: 'BENE-1001',
            provider_id: 'PROV-9001',
            claim_id: 'CLM-DEMO-001',
            dos,
            claim_setting: setting,
            hcpcs_code: normalizeCode(r.code),
            units: Math.max(1, Number(r.units) || 1),
            modifiers: normalizeMods(r.mod),
          }))
      }

      if (mode === 'rule' && compiledRule) {
        const syntheticEdit: FiredEdit = {
          rule_id: compiledRule.rule_id,
          cms_table_version: hasQ1 ? 'v330r0' : 'v323r0',
          claim_setting: compiledRule.setting ?? setting,
          edit_type: compiledRule.rule_type,
          hcpcs_code: compiledRule.col1_code ?? undefined,
          paired_code: compiledRule.col2_code || undefined,
          explanation: `Custom rule draft: ${compiledRule.description || ruleText}`,
        }
        const res = await api.investigateEdit(syntheticEdit, encounterLines, 'medicare')
        setAiResult(res)
      } else {
        const targetEdit: FiredEdit =
          firedEdits[0] ?? {
            rule_id: 'NCCI-CLEAN-CHECK',
            cms_table_version: quartersUsed[0] === '2027Q1' ? 'v330r0' : 'v323r0',
            claim_setting: setting,
            edit_type: 'CLEAN',
            hcpcs_code: encounterLines[0]?.hcpcs_code,
            explanation:
              'No deterministic NCCI edits fired. Provide policy context and documentation guidance.',
          }
        const res = await api.investigateEdit(targetEdit, encounterLines, 'medicare')
        setAiResult(res)
      }
    } catch (err) {
      setAiError(err instanceof Error ? err.message : 'AI agent request failed.')
    } finally {
      setAiLoading(false)
    }
  }

  // Output status pill label & style
  let statusLabel = 'Ready'
  let statusClass = 'bg-gray-100 text-gray-500'
  if (mode === 'claim' && hasChecked) {
    if (firedEdits.length === 0) {
      statusLabel = 'Passed'
      statusClass = 'bg-emerald-50 text-emerald-700'
    } else {
      statusLabel = `${firedEdits.length} ${firedEdits.length === 1 ? 'Edit' : 'Edits'} Fired`
      statusClass = 'bg-red-50 text-red-700'
    }
  } else if (mode === 'rule' && compiledRule) {
    statusLabel = publishedInfo ? 'Published' : 'Rule Ready'
    statusClass = publishedInfo ? 'bg-emerald-50 text-emerald-700' : 'bg-blue-50 text-blue-700'
  }

  const streamLines = Number(streamSummary?.lines_processed ?? streamSummary?.total_lines ?? 0)
  const streamElapsed = Number(streamSummary?.elapsed_s ?? 0)
  const streamLps = Math.round(
    Number(streamSummary?.lines_per_sec ?? streamSummary?.throughput_lps ?? 0),
  )
  const streamDropped = Number(streamSummary?.dropped_lines ?? 0)

  const conflictItems = conflictReport?.conflicts ?? []
  const hasConflicts = Boolean(conflictReport?.has_conflicts || conflictItems.length > 0)

  return (
    <div className="min-h-screen bg-white text-gray-900">
      <main className="mx-auto max-w-3xl px-5 py-8">
        {/* A. Floating Top Pill Bar */}
        <div className="mb-10 flex flex-col items-center gap-2">
          <div className="inline-flex items-center gap-2 rounded-full border border-gray-200 bg-white px-3 py-1.5 shadow-[0_1px_2px_rgba(0,0,0,0.03)]">
            <span className="inline-flex items-center gap-1.5 rounded-full bg-gray-100 px-2.5 py-0.5 text-xs font-medium text-gray-800">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
              {hasQ1 ? '2026Q4 + 2027Q1' : '2026Q4 Active'}
            </span>

            <span className="h-4 w-px bg-gray-200" />

            <button
              type="button"
              onClick={() => void handleHotReloadQ1()}
              disabled={reloadingQ1 || hasQ1}
              className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium transition ${
                hasQ1
                  ? 'text-emerald-700'
                  : 'text-gray-600 hover:bg-gray-100 hover:text-gray-900 disabled:opacity-60'
              }`}
            >
              {hasQ1 ? (
                <>
                  <Check className="h-3.5 w-3.5" />
                  2027Q1 Live
                </>
              ) : (
                <>
                  <RefreshCw className={`h-3 w-3 ${reloadingQ1 ? 'animate-spin' : ''}`} />
                  {reloadingQ1 ? 'Reloading 2027Q1...' : 'Hot Reload 2027Q1'}
                </>
              )}
            </button>

            <button
              type="button"
              onClick={() => void handleRun1MStream()}
              disabled={streaming1M}
              className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium text-gray-600 transition hover:bg-gray-100 hover:text-gray-900 disabled:opacity-60"
            >
              <Zap className={`h-3 w-3 ${streaming1M ? 'animate-pulse text-amber-500' : ''}`} />
              {streaming1M ? 'Running 1M...' : '1M Stream Test'}
            </button>
          </div>

          {streamSummary && (
            <div className="inline-flex items-center gap-2 rounded-full border border-gray-200 bg-gray-50 px-3.5 py-1 text-xs text-gray-700">
              <span className="font-medium text-gray-900">
                {streamLines.toLocaleString()} lines
              </span>
              <span className="text-gray-300">·</span>
              <span>{streamElapsed.toFixed(2)}s</span>
              <span className="text-gray-300">·</span>
              <span>{streamLps.toLocaleString()} lines/sec</span>
              <span className="text-gray-300">·</span>
              <span className="font-medium text-emerald-700">{streamDropped} dropped</span>
              <button
                type="button"
                onClick={() => setStreamSummary(null)}
                className="ml-1 text-gray-400 hover:text-gray-700"
                aria-label="Dismiss stream result"
              >
                <X className="h-3 w-3" />
              </button>
            </div>
          )}

          {topError && (
            <div className="rounded-full border border-red-200 bg-red-50 px-3 py-1 text-xs text-red-700">
              {topError}
            </div>
          )}
        </div>

        {/* B. Page Title Row */}
        <header className="mb-6 flex items-end justify-between gap-4">
          <div>
            <h1 className="text-3xl font-semibold tracking-tight text-gray-900">
              Claims <span className="text-[#2563EB]">Auditor</span>
            </h1>
            <p className="mt-1 max-w-lg text-sm text-gray-500">
              Enter a claim or plain-English rule to run deterministic NCCI checks, or invoke the AI
              agent when needed.
            </p>
          </div>
          <button
            type="button"
            onClick={handleClear}
            className="inline-flex shrink-0 items-center gap-1.5 rounded-full border border-gray-200 bg-white px-4 py-1.5 text-xs font-medium text-gray-700 transition hover:bg-gray-50"
          >
            <RefreshCw className="h-3 w-3" />
            Clear
          </button>
        </header>

        {/* C. Card 1 — Input */}
        <section className="mb-5 rounded-2xl border border-gray-200 bg-white p-5">
          {/* Card Header + Sample Input Chips */}
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-base font-semibold text-gray-900">Input</h2>
            <span className="rounded-full bg-[#2563EB]/10 px-2.5 py-0.5 text-[11px] font-medium text-[#2563EB]">
              Step 1
            </span>
          </div>

          <div className="mt-3 flex flex-wrap gap-1.5">
            <button
              type="button"
              onClick={() => applySample('ptp_hard')}
              className="rounded-full bg-gray-100 px-3 py-1 text-xs font-medium text-gray-700 transition hover:bg-gray-200"
            >
              PTP Hard Block
            </button>
            <button
              type="button"
              onClick={() => applySample('mod59_bypass')}
              className="rounded-full bg-gray-100 px-3 py-1 text-xs font-medium text-gray-700 transition hover:bg-gray-200"
            >
              Mod 59 Bypass
            </button>
            <button
              type="button"
              onClick={() => applySample('mue_daily')}
              className="rounded-full bg-gray-100 px-3 py-1 text-xs font-medium text-gray-700 transition hover:bg-gray-200"
            >
              MUE Per-Day Limit
            </button>
            <button
              type="button"
              onClick={() => applySample('temporal')}
              className="rounded-full bg-gray-100 px-3 py-1 text-xs font-medium text-gray-700 transition hover:bg-gray-200"
            >
              Q4 vs Q1 Temporal
            </button>
            <button
              type="button"
              onClick={() => applySample('custom_rule')}
              className="rounded-full bg-gray-100 px-3 py-1 text-xs font-medium text-gray-700 transition hover:bg-gray-200"
            >
              Custom Rule (NL)
            </button>
          </div>

          {/* Input Body */}
          <div className="mt-5">
            {mode === 'claim' ? (
              <div className="space-y-4">
                {/* Date of Service + Setting pills */}
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex flex-wrap items-center gap-2.5">
                    <label htmlFor="dos-input" className="text-xs font-medium text-gray-600">
                      Date of Service
                    </label>
                    <input
                      id="dos-input"
                      type="date"
                      value={dosIso}
                      onChange={(e) => setDosIso(e.target.value)}
                      className="rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-sm text-gray-900 focus:border-gray-400 focus:outline-none"
                    />
                    {temporalHint && (
                      <div className="inline-flex items-center gap-1 text-[11px]">
                        <button
                          type="button"
                          onClick={() => setDosIso('2026-11-12')}
                          className={`rounded-full px-2 py-0.5 font-medium transition ${
                            dosIso < '2027-01-01'
                              ? 'bg-gray-900 text-white'
                              : 'bg-gray-100 text-gray-600 hover:bg-gray-200'
                          }`}
                        >
                          2026Q4
                        </button>
                        <button
                          type="button"
                          onClick={() => setDosIso('2027-01-15')}
                          className={`rounded-full px-2 py-0.5 font-medium transition ${
                            dosIso >= '2027-01-01'
                              ? 'bg-gray-900 text-white'
                              : 'bg-gray-100 text-gray-600 hover:bg-gray-200'
                          }`}
                        >
                          2027Q1
                        </button>
                      </div>
                    )}
                  </div>

                  <div className="inline-flex items-center gap-1.5">
                    {SETTINGS.map((opt) => (
                      <button
                        key={opt.value}
                        type="button"
                        onClick={() => setSetting(opt.value)}
                        className={`rounded-full px-3 py-1 text-xs font-medium transition ${
                          setting === opt.value
                            ? 'bg-gray-900 text-white'
                            : 'bg-gray-100 text-gray-600 hover:bg-gray-200'
                        }`}
                      >
                        {opt.label}
                      </button>
                    ))}
                  </div>
                </div>

                {/* Minimal Claim Line Rows */}
                <div className="space-y-2.5">
                  {rows.map((row, idx) => (
                    <div key={idx} className="grid grid-cols-12 items-center gap-2.5">
                      <input
                        type="text"
                        value={row.code}
                        onChange={(e) => updateRow(idx, { code: e.target.value })}
                        placeholder="CPT/HCPCS"
                        maxLength={5}
                        aria-label={`CPT or HCPCS code line ${idx + 1}`}
                        className="col-span-5 rounded-lg border border-gray-200 bg-white px-3 py-2 font-mono text-sm uppercase text-gray-900 placeholder:font-sans placeholder:text-gray-400 focus:border-gray-400 focus:outline-none"
                      />
                      <input
                        type="text"
                        value={row.mod}
                        onChange={(e) => updateRow(idx, { mod: e.target.value })}
                        placeholder="Mod"
                        aria-label={`Modifier line ${idx + 1}`}
                        className="col-span-3 rounded-lg border border-gray-200 bg-white px-3 py-2 font-mono text-sm uppercase text-gray-900 placeholder:font-sans placeholder:text-gray-400 focus:border-gray-400 focus:outline-none"
                      />
                      <input
                        type="number"
                        min={1}
                        value={row.units}
                        onChange={(e) =>
                          updateRow(idx, { units: Math.max(1, Number(e.target.value) || 1) })
                        }
                        placeholder="Units"
                        aria-label={`Units line ${idx + 1}`}
                        className="col-span-3 rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm text-gray-900 focus:border-gray-400 focus:outline-none"
                      />
                      <button
                        type="button"
                        onClick={() => removeRow(idx)}
                        disabled={rows.length <= 1}
                        aria-label={`Remove line ${idx + 1}`}
                        className="col-span-1 flex h-9 items-center justify-center rounded-lg text-gray-400 transition hover:bg-gray-100 hover:text-gray-700 disabled:opacity-30"
                      >
                        <X className="h-4 w-4" />
                      </button>
                    </div>
                  ))}
                </div>

                <button
                  type="button"
                  onClick={addRow}
                  className="inline-flex items-center gap-1 text-xs font-medium text-[#2563EB] transition hover:opacity-80"
                >
                  <Plus className="h-3.5 w-3.5" />
                  Add line
                </button>
              </div>
            ) : (
              <textarea
                value={ruleText}
                onChange={(e) => setRuleText(e.target.value)}
                rows={4}
                placeholder='e.g. "Cap CPT 93000 at 2 units per day for practitioner claims"'
                className="w-full rounded-xl border border-gray-200 bg-white p-3.5 text-sm text-gray-900 placeholder:text-gray-400 focus:border-gray-400 focus:outline-none"
              />
            )}
          </div>

          {/* Card Footer: Mode Toggle Pills + Primary CTA */}
          <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-gray-100 pt-4">
            <div className="inline-flex items-center rounded-full bg-gray-100 p-1">
              <button
                type="button"
                onClick={() => {
                  setMode('claim')
                  setOutputError(null)
                }}
                className={`rounded-full px-3.5 py-1 text-xs font-medium transition ${
                  mode === 'claim'
                    ? 'bg-gray-900 text-white'
                    : 'text-gray-600 hover:text-gray-900'
                }`}
              >
                Claim Check
              </button>
              <button
                type="button"
                onClick={() => {
                  setMode('rule')
                  setOutputError(null)
                }}
                className={`rounded-full px-3.5 py-1 text-xs font-medium transition ${
                  mode === 'rule'
                    ? 'bg-gray-900 text-white'
                    : 'text-gray-600 hover:text-gray-900'
                }`}
              >
                New Rule
              </button>
            </div>

            {mode === 'claim' ? (
              <button
                type="button"
                onClick={() => void handleRunCheck()}
                disabled={checking}
                className="rounded-full bg-gray-900 px-6 py-2 text-sm font-medium text-white transition hover:bg-gray-800 disabled:opacity-60"
              >
                {checking ? 'Checking...' : 'Run Check'}
              </button>
            ) : (
              <button
                type="button"
                onClick={() => void handleCompileRule()}
                disabled={compiling}
                className="rounded-full bg-gray-900 px-6 py-2 text-sm font-medium text-white transition hover:bg-gray-800 disabled:opacity-60"
              >
                {compiling ? 'Compiling...' : 'Compile Rule'}
              </button>
            )}
          </div>
        </section>

        {/* D. Card 2 — Output */}
        <section className="rounded-2xl border border-gray-200 bg-white p-5">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-base font-semibold text-gray-900">Output</h2>
            <span className={`rounded-full px-3 py-0.5 text-xs font-medium ${statusClass}`}>
              {statusLabel}
            </span>
          </div>

          {outputError && (
            <div className="mt-4 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs text-red-700">
              {outputError}
            </div>
          )}

          {/* Main Output Content */}
          <div className="mt-4 min-h-[110px]">
            {mode === 'claim' ? (
              !hasChecked ? (
                <div className="flex h-28 items-center justify-center text-center text-sm text-gray-400">
                  Click a sample input above or enter a claim to see instant deterministic results.
                </div>
              ) : firedEdits.length === 0 ? (
                <div className="rounded-xl border border-emerald-200 bg-emerald-50/60 px-4 py-4 text-sm font-medium text-emerald-800">
                  <div className="flex items-center gap-2">
                    <Check className="h-4 w-4 text-emerald-600" />
                    No NCCI edits fired — Claim passed
                  </div>
                  {quartersUsed.length > 0 && (
                    <p className="mt-1 text-xs font-normal text-emerald-700">
                      Evaluated against CMS table quarter: {quartersUsed.join(', ')}
                    </p>
                  )}
                </div>
              ) : (
                <div className="divide-y divide-gray-100 rounded-xl border border-gray-200">
                  {firedEdits.map((edit, idx) => (
                    <div key={`${edit.rule_id}-${idx}`} className="p-3.5">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="rounded-full bg-gray-900 px-2.5 py-0.5 font-mono text-[11px] font-medium text-white">
                          {edit.rule_id}
                        </span>
                        <span className="rounded-full bg-gray-100 px-2.5 py-0.5 font-mono text-[11px] font-medium text-gray-700">
                          {edit.quarter ?? (edit.dos && edit.dos >= 20270101 ? '2027Q1' : '2026Q4')}
                        </span>
                        <span className="rounded-full border border-gray-200 bg-white px-2.5 py-0.5 text-[11px] font-medium text-gray-700">
                          {edit.edit_type}
                        </span>
                        {edit.hcpcs_code && (
                          <span className="font-mono text-[11px] text-gray-500">
                            {edit.hcpcs_code}
                            {edit.paired_code ? ` / ${edit.paired_code}` : ''}
                          </span>
                        )}
                      </div>
                      <p className="mt-2 text-sm leading-relaxed text-gray-700">
                        {edit.explanation}
                      </p>
                    </div>
                  ))}
                </div>
              )
            ) : !compiledRule ? (
              <div className="flex h-28 items-center justify-center text-center text-sm text-gray-400">
                Enter a plain-English rule above or click “Custom Rule (NL)” to compile it into a
                validated rule.
              </div>
            ) : (
              <div className="space-y-3">
                <div className="rounded-xl border border-gray-200 p-4">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="rounded-full bg-gray-900 px-2.5 py-0.5 font-mono text-[11px] font-medium text-white">
                      {compiledRule.rule_id}
                    </span>
                    <span className="rounded-full bg-gray-100 px-2.5 py-0.5 text-[11px] font-medium text-gray-700">
                      {compiledRule.rule_type}
                    </span>
                    <span className="rounded-full border border-gray-200 bg-white px-2.5 py-0.5 text-[11px] font-medium text-gray-600">
                      {compilerBackend || 'deterministic_fallback'}
                    </span>
                    <span
                      className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                        hasConflicts
                          ? 'bg-amber-50 text-amber-800'
                          : 'bg-emerald-50 text-emerald-700'
                      }`}
                    >
                      {hasConflicts
                        ? `${conflictItems.length || 1} Conflict${conflictItems.length === 1 ? '' : 's'}`
                        : 'No Conflicts'}
                    </span>
                  </div>

                  <div className="mt-3 grid grid-cols-2 gap-3 text-xs sm:grid-cols-4">
                    <div>
                      <div className="text-gray-400">Code(s)</div>
                      <div className="mt-0.5 font-mono font-medium text-gray-900">
                        {compiledRule.col1_code || '—'}
                        {compiledRule.col2_code ? ` / ${compiledRule.col2_code}` : ''}
                      </div>
                    </div>
                    <div>
                      <div className="text-gray-400">Limit / Mod</div>
                      <div className="mt-0.5 font-mono font-medium text-gray-900">
                        {compiledRule.rule_type === 'MUE_LIMIT'
                          ? `${compiledRule.mue_value ?? 0} units (MAI ${compiledRule.mai ?? 1})`
                          : compiledRule.rule_type === 'PTP_PAIR'
                            ? `CCMI ${compiledRule.modifier_indicator ?? 0}`
                            : (compiledRule.required_modifiers ?? []).join(', ') || 'Exclude'}
                      </div>
                    </div>
                    <div>
                      <div className="text-gray-400">Setting</div>
                      <div className="mt-0.5 font-medium capitalize text-gray-900">
                        {compiledRule.setting ?? 'practitioner'}
                      </div>
                    </div>
                    <div>
                      <div className="text-gray-400">Action</div>
                      <div className="mt-0.5 font-medium text-gray-900">
                        {compiledRule.action ?? 'DENY'}
                      </div>
                    </div>
                  </div>

                  {hasConflicts && conflictItems.length > 0 && (
                    <div className="mt-3 space-y-1 border-t border-gray-100 pt-2.5 text-xs text-amber-800">
                      {conflictItems.slice(0, 3).map((c, idx) => (
                        <div key={idx}>• {c.message}</div>
                      ))}
                    </div>
                  )}
                </div>

                {simReport && (
                  <div className="flex flex-wrap items-center gap-3 rounded-xl border border-gray-200 bg-gray-50 px-4 py-2.5 text-xs text-gray-700">
                    <span className="font-medium text-gray-900">Simulation</span>
                    <span>
                      {(simReport.lines_evaluated ?? simReport.sample_size ?? 0).toLocaleString()}{' '}
                      lines
                    </span>
                    <span className="text-gray-300">·</span>
                    <span>
                      Edits: {simReport.before_edit_count ?? simReport.before_edits ?? 0} →{' '}
                      {simReport.after_edit_count ?? simReport.after_edits ?? 0}
                    </span>
                    <span className="text-gray-300">·</span>
                    <span className="font-medium text-gray-900">
                      +{simReport.newly_fired_count ?? simReport.delta_count ?? simReport.delta ?? 0}{' '}
                      new ({Number(simReport.delta_pct ?? 0).toFixed(2)}%)
                    </span>
                  </div>
                )}

                {publishedInfo && (
                  <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-medium text-emerald-800">
                    {publishedInfo}
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Bottom Action Bar */}
          <div className="mt-5 flex flex-wrap items-center justify-between gap-2 border-t border-gray-100 pt-4">
            <div className="flex items-center gap-2">
              {mode === 'rule' && compiledRule && (
                <>
                  <button
                    type="button"
                    onClick={() => void handleSimulateRule()}
                    disabled={simulating}
                    className="rounded-full border border-gray-200 bg-white px-4 py-1.5 text-xs font-medium text-gray-700 transition hover:bg-gray-50 disabled:opacity-60"
                  >
                    {simulating ? 'Simulating...' : 'Simulate'}
                  </button>
                  <button
                    type="button"
                    onClick={() => void handlePublishRule()}
                    disabled={publishing || Boolean(publishedInfo)}
                    className="rounded-full bg-gray-900 px-4 py-1.5 text-xs font-medium text-white transition hover:bg-gray-800 disabled:opacity-60"
                  >
                    {publishing ? 'Publishing...' : publishedInfo ? 'Published' : 'Publish Rule'}
                  </button>
                </>
              )}
            </div>

            <button
              type="button"
              onClick={() => void handleAskAiAgent()}
              disabled={aiLoading}
              className="inline-flex items-center gap-1.5 rounded-full border border-gray-200 bg-white px-4 py-1.5 text-xs font-medium text-gray-800 transition hover:bg-gray-50 disabled:opacity-60"
            >
              <Sparkles className="h-3.5 w-3.5 text-[#2563EB]" />
              {aiLoading ? 'Asking AI Agent...' : 'Ask AI Agent'}
            </button>
          </div>

          {/* Expandable On-Demand AI Agent Panel */}
          {aiOpen && (
            <div className="mt-4 rounded-xl border border-gray-200 bg-gray-50 p-4">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <Sparkles className="h-3.5 w-3.5 text-[#2563EB]" />
                  <span className="text-xs font-semibold text-gray-900">AI Agent Guidance</span>
                  {aiResult?.backend && (
                    <span className="rounded-full border border-gray-200 bg-white px-2 py-0.5 font-mono text-[10px] text-gray-600">
                      {aiResult.backend}
                    </span>
                  )}
                  {aiResult?.verdict && (
                    <span className="rounded-full bg-gray-900 px-2 py-0.5 text-[10px] font-medium text-white">
                      {aiResult.verdict}
                    </span>
                  )}
                </div>
                <button
                  type="button"
                  onClick={() => setAiOpen(false)}
                  className="rounded-md p-1 text-gray-400 hover:bg-gray-200/70 hover:text-gray-700"
                  aria-label="Close AI Agent panel"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>

              {aiLoading ? (
                <p className="mt-3 text-xs text-gray-500">
                  Querying policy guidelines and evaluating encounter context...
                </p>
              ) : aiError ? (
                <p className="mt-3 text-xs text-red-700">{aiError}</p>
              ) : aiResult ? (
                <div className="mt-3 space-y-2.5 text-xs leading-relaxed text-gray-700">
                  <p className="whitespace-pre-wrap">
                    {aiResult.summary ?? aiResult.explanation ?? aiResult.analysis ?? ''}
                  </p>

                  {aiResult.recommended_actions && aiResult.recommended_actions.length > 0 && (
                    <ul className="space-y-1 text-gray-600">
                      {aiResult.recommended_actions.map((act, i) => (
                        <li key={i}>• {act}</li>
                      ))}
                    </ul>
                  )}

                  {aiResult.citations && aiResult.citations.length > 0 && (
                    <div className="flex flex-wrap gap-1.5 pt-1">
                      {aiResult.citations.map((c, i) => (
                        <span
                          key={i}
                          className="rounded-full border border-gray-200 bg-white px-2.5 py-0.5 font-mono text-[10px] text-gray-600"
                        >
                          {typeof c === 'string' ? c : c.doc_id}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              ) : null}
            </div>
          )}
        </section>
      </main>
    </div>
  )
}

export default App
