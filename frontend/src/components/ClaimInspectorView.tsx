import { useState } from 'react'
import {
  AlertCircle,
  BookOpen,
  CheckCircle2,
  ClipboardList,
  Plus,
  Search,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react'
import { api } from '../api'
import type {
  ClaimLineInput,
  ClaimSetting,
  EvaluateClaimsResponse,
  FiredEdit,
  InvestigateResponse,
  PolicyCitation,
} from '../types'

interface Preset {
  id: string
  label: string
  badge: string
  lines: ClaimLineInput[]
}

const PRESETS: Preset[] = [
  {
    id: 'ptp-ccmi-0',
    label: 'PTP CCMI 0 (Always Fire)',
    badge: 'CCMI 0',
    lines: [
      {
        line_id: 'L1',
        beneficiary_id: 'BENE-1001',
        provider_id: 'PROV-9001',
        claim_id: 'CLM-2026-001',
        dos: 20261115,
        claim_setting: 'practitioner',
        hcpcs_code: '00100',
        units: 1,
        modifiers: [],
      },
      {
        line_id: 'L2',
        beneficiary_id: 'BENE-1001',
        provider_id: 'PROV-9001',
        claim_id: 'CLM-2026-001',
        dos: 20261115,
        claim_setting: 'practitioner',
        hcpcs_code: '01996',
        units: 1,
        modifiers: ['59'],
      },
    ],
  },
  {
    id: 'ptp-ccmi-1-nomod',
    label: 'PTP CCMI 1 (No Mod)',
    badge: 'CCMI 1',
    lines: [
      {
        line_id: 'L1',
        beneficiary_id: 'BENE-1002',
        provider_id: 'PROV-9001',
        claim_id: 'CLM-2026-002',
        dos: 20261120,
        claim_setting: 'practitioner',
        hcpcs_code: '99214',
        units: 1,
        modifiers: [],
      },
      {
        line_id: 'L2',
        beneficiary_id: 'BENE-1002',
        provider_id: 'PROV-9001',
        claim_id: 'CLM-2026-002',
        dos: 20261120,
        claim_setting: 'practitioner',
        hcpcs_code: '93000',
        units: 1,
        modifiers: [],
      },
    ],
  },
  {
    id: 'ptp-ccmi-1-bypass',
    label: 'PTP CCMI 1 (Bypass 59/XE)',
    badge: 'Bypass',
    lines: [
      {
        line_id: 'L1',
        beneficiary_id: 'BENE-1003',
        provider_id: 'PROV-9001',
        claim_id: 'CLM-2026-003',
        dos: 20261120,
        claim_setting: 'practitioner',
        hcpcs_code: '99214',
        units: 1,
        modifiers: [],
      },
      {
        line_id: 'L2',
        beneficiary_id: 'BENE-1003',
        provider_id: 'PROV-9001',
        claim_id: 'CLM-2026-003',
        dos: 20261120,
        claim_setting: 'practitioner',
        hcpcs_code: '93000',
        units: 1,
        modifiers: ['XE'],
      },
    ],
  },
  {
    id: 'ptp-ccmi-1-nonbypass',
    label: 'PTP CCMI 1 (Non-Bypass 22/26)',
    badge: 'Non-Bypass',
    lines: [
      {
        line_id: 'L1',
        beneficiary_id: 'BENE-1004',
        provider_id: 'PROV-9001',
        claim_id: 'CLM-2026-004',
        dos: 20261120,
        claim_setting: 'practitioner',
        hcpcs_code: '99214',
        units: 1,
        modifiers: [],
      },
      {
        line_id: 'L2',
        beneficiary_id: 'BENE-1004',
        provider_id: 'PROV-9001',
        claim_id: 'CLM-2026-004',
        dos: 20261120,
        claim_setting: 'practitioner',
        hcpcs_code: '93000',
        units: 1,
        modifiers: ['26'],
      },
    ],
  },
  {
    id: 'mue-mai-1',
    label: 'MUE MAI 1 (Per-Line)',
    badge: 'MAI 1',
    lines: [
      {
        line_id: 'L1',
        beneficiary_id: 'BENE-2001',
        provider_id: 'PROV-9002',
        claim_id: 'CLM-2026-010',
        dos: 20261201,
        claim_setting: 'practitioner',
        hcpcs_code: '99214',
        units: 3,
        modifiers: [],
      },
      {
        line_id: 'L2',
        beneficiary_id: 'BENE-2001',
        provider_id: 'PROV-9002',
        claim_id: 'CLM-2026-010',
        dos: 20261201,
        claim_setting: 'practitioner',
        hcpcs_code: '93000',
        units: 1,
        modifiers: [],
      },
    ],
  },
  {
    id: 'mue-mai-23',
    label: 'MUE MAI 2/3 (Cross-Claim DOS)',
    badge: 'MAI 2/3',
    lines: [
      {
        line_id: 'L1',
        beneficiary_id: 'BENE-3001',
        provider_id: 'PROV-9003',
        claim_id: 'CLM-A',
        dos: 20261205,
        claim_setting: 'hospital',
        hcpcs_code: '71046',
        units: 2,
        modifiers: [],
      },
      {
        line_id: 'L2',
        beneficiary_id: 'BENE-3001',
        provider_id: 'PROV-9003',
        claim_id: 'CLM-B',
        dos: 20261205,
        claim_setting: 'hospital',
        hcpcs_code: '71046',
        units: 2,
        modifiers: [],
      },
    ],
  },
  {
    id: 'temporal-quarters',
    label: '2026Q4 vs 2027Q1 Routing',
    badge: 'Temporal',
    lines: [
      {
        line_id: 'L1',
        beneficiary_id: 'BENE-4001',
        provider_id: 'PROV-9004',
        claim_id: 'CLM-Q4',
        dos: 20261215,
        claim_setting: 'practitioner',
        hcpcs_code: '99213',
        units: 1,
        modifiers: [],
      },
      {
        line_id: 'L2',
        beneficiary_id: 'BENE-4001',
        provider_id: 'PROV-9004',
        claim_id: 'CLM-Q1',
        dos: 20270115,
        claim_setting: 'practitioner',
        hcpcs_code: '99213',
        units: 1,
        modifiers: [],
      },
    ],
  },
]

export function ClaimInspectorView() {
  const [lines, setLines] = useState<ClaimLineInput[]>(PRESETS[0].lines)
  const [payer, setPayer] = useState<'medicare' | 'commercial_bcbs'>('medicare')
  const [result, setResult] = useState<EvaluateClaimsResponse | null>(null)
  const [evaluating, setEvaluating] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const [selectedEdit, setSelectedEdit] = useState<FiredEdit | null>(null)
  const [investigating, setInvestigating] = useState(false)
  const [investigation, setInvestigation] = useState<InvestigateResponse | null>(null)

  function loadPreset(preset: Preset) {
    setLines(preset.lines.map((l) => ({ ...l, modifiers: [...l.modifiers] })))
    setResult(null)
    setSelectedEdit(null)
    setInvestigation(null)
    setError(null)
  }

  function updateLine<K extends keyof ClaimLineInput>(
    index: number,
    field: K,
    value: ClaimLineInput[K],
  ) {
    setLines((prev) =>
      prev.map((row, idx) => (idx === index ? { ...row, [field]: value } : row)),
    )
  }

  function addLine() {
    const template = lines[lines.length - 1]
    setLines((prev) => [
      ...prev,
      {
        line_id: `L${prev.length + 1}`,
        beneficiary_id: template?.beneficiary_id ?? 'BENE-1001',
        provider_id: template?.provider_id ?? 'PROV-9001',
        claim_id: template?.claim_id ?? 'CLM-2026-001',
        dos: template?.dos ?? 20261115,
        claim_setting: template?.claim_setting ?? 'practitioner',
        hcpcs_code: '99213',
        units: 1,
        modifiers: [],
      },
    ])
  }

  function removeLine(index: number) {
    setLines((prev) => prev.filter((_, idx) => idx !== index))
  }

  async function handleAuditEncounter() {
    if (lines.length === 0) return
    setEvaluating(true)
    setError(null)
    setSelectedEdit(null)
    setInvestigation(null)
    try {
      const normalized = lines.map((l, idx) => ({
        ...l,
        line_num: idx + 1,
        hcpcs_code: l.hcpcs_code.trim().toUpperCase().padStart(5, '0').slice(0, 5),
        modifiers: l.modifiers.map((m) => m.trim().toUpperCase()).filter(Boolean),
      }))
      const res = await api.evaluateClaims(normalized)
      setResult(res)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to evaluate encounter')
    } finally {
      setEvaluating(false)
    }
  }

  async function handleInvestigate(edit: FiredEdit) {
    setSelectedEdit(edit)
    setInvestigating(true)
    setInvestigation(null)
    try {
      const res = await api.investigateEdit(edit, lines, payer)
      setInvestigation(res)
    } catch (err) {
      setInvestigation({
        backend: 'error',
        explanation: err instanceof Error ? err.message : 'Investigation failed',
      })
    } finally {
      setInvestigating(false)
    }
  }

  const firedEdits = result?.fired_edits ?? []
  const actions = investigation?.recommended_actions ?? investigation?.recommendations ?? []
  const verdict = investigation?.verdict

  return (
    <div className="space-y-6">
      <div className="rounded-2xl border border-slate-800/80 bg-slate-900/70 p-4">
        <div className="mb-2.5 flex items-center gap-2 text-xs font-medium uppercase tracking-wider text-slate-400">
          <ClipboardList className="h-3.5 w-3.5 text-cyan-400" />
          Load Sample Encounter Preset
        </div>
        <div className="flex flex-wrap gap-2">
          {PRESETS.map((preset) => (
            <button
              key={preset.id}
              onClick={() => loadPreset(preset)}
              className="group inline-flex items-center gap-1.5 rounded-lg border border-slate-700/80 bg-slate-950/60 px-3 py-1.5 text-xs text-slate-200 transition hover:border-cyan-500/50 hover:bg-cyan-500/10"
            >
              <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-cyan-300 group-hover:bg-cyan-500/20">
                {preset.badge}
              </span>
              <span>{preset.label}</span>
            </button>
          ))}
        </div>
      </div>

      <div className="rounded-2xl border border-slate-800/80 bg-slate-900/70 p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-slate-100">Encounter Claim Lines</h3>
            <p className="text-xs text-slate-400">
              Leading zeros are preserved for 5-char HCPCS/CPT codes (e.g., <code className="text-cyan-300">00100</code>).
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <select
              value={payer}
              onChange={(e) => setPayer(e.target.value as 'medicare' | 'commercial_bcbs')}
              className="rounded-xl border border-slate-700 bg-slate-950/90 px-3 py-2 text-xs font-medium text-slate-200 outline-none focus:border-cyan-500"
              title="Payer policy context for Gemini Copilot"
            >
              <option value="medicare">Payer: Medicare</option>
              <option value="commercial_bcbs">Payer: Commercial BCBS</option>
            </select>
            <button
              onClick={addLine}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-800 px-3 py-2 text-xs font-medium text-slate-200 transition hover:bg-slate-700"
            >
              <Plus className="h-3.5 w-3.5" />
              Add Line
            </button>
            <button
              onClick={() => void handleAuditEncounter()}
              disabled={evaluating || lines.length === 0}
              className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-cyan-500 to-indigo-500 px-4 py-2 text-xs font-semibold text-white shadow-lg shadow-cyan-500/20 transition hover:from-cyan-400 hover:to-indigo-400 disabled:opacity-60"
            >
              <Search className="h-3.5 w-3.5" />
              {evaluating ? 'Auditing...' : 'Audit Encounter'}
            </button>
          </div>
        </div>

        <div className="mt-4 overflow-x-auto">
          <table className="w-full min-w-[820px] text-left text-xs">
            <thead>
              <tr className="border-b border-slate-800 text-[10px] uppercase tracking-wider text-slate-400">
                <th className="pb-2 pr-2">Beneficiary</th>
                <th className="pb-2 pr-2">Provider</th>
                <th className="pb-2 pr-2">Claim ID</th>
                <th className="pb-2 pr-2">DOS (YYYYMMDD)</th>
                <th className="pb-2 pr-2">Setting</th>
                <th className="pb-2 pr-2">HCPCS</th>
                <th className="pb-2 pr-2 w-20">Units</th>
                <th className="pb-2 pr-2">Modifiers</th>
                <th className="pb-2 w-10"></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60">
              {lines.map((line, idx) => (
                <tr key={idx}>
                  <td className="py-2 pr-2">
                    <input
                      value={line.beneficiary_id}
                      onChange={(e) => updateLine(idx, 'beneficiary_id', e.target.value)}
                      className="w-28 rounded-lg border border-slate-800 bg-slate-950/80 px-2 py-1.5 font-mono text-xs text-slate-200 outline-none focus:border-cyan-500"
                    />
                  </td>
                  <td className="py-2 pr-2">
                    <input
                      value={line.provider_id}
                      onChange={(e) => updateLine(idx, 'provider_id', e.target.value)}
                      className="w-28 rounded-lg border border-slate-800 bg-slate-950/80 px-2 py-1.5 font-mono text-xs text-slate-200 outline-none focus:border-cyan-500"
                    />
                  </td>
                  <td className="py-2 pr-2">
                    <input
                      value={line.claim_id}
                      onChange={(e) => updateLine(idx, 'claim_id', e.target.value)}
                      className="w-28 rounded-lg border border-slate-800 bg-slate-950/80 px-2 py-1.5 font-mono text-xs text-slate-200 outline-none focus:border-cyan-500"
                    />
                  </td>
                  <td className="py-2 pr-2">
                    <input
                      type="number"
                      value={line.dos}
                      onChange={(e) => updateLine(idx, 'dos', Number(e.target.value) || 20261115)}
                      className="w-28 rounded-lg border border-slate-800 bg-slate-950/80 px-2 py-1.5 font-mono text-xs text-slate-200 outline-none focus:border-cyan-500"
                    />
                  </td>
                  <td className="py-2 pr-2">
                    <select
                      value={line.claim_setting}
                      onChange={(e) =>
                        updateLine(idx, 'claim_setting', e.target.value as ClaimSetting)
                      }
                      className="rounded-lg border border-slate-800 bg-slate-950/80 px-2 py-1.5 text-xs text-slate-200 outline-none focus:border-cyan-500"
                    >
                      <option value="practitioner">practitioner</option>
                      <option value="hospital">hospital</option>
                      <option value="dme">dme</option>
                    </select>
                  </td>
                  <td className="py-2 pr-2">
                    <input
                      value={line.hcpcs_code}
                      maxLength={5}
                      onChange={(e) => updateLine(idx, 'hcpcs_code', e.target.value.toUpperCase())}
                      className="w-20 rounded-lg border border-slate-800 bg-slate-950/80 px-2 py-1.5 font-mono text-xs font-semibold text-cyan-300 outline-none focus:border-cyan-500"
                    />
                  </td>
                  <td className="py-2 pr-2">
                    <input
                      type="number"
                      min={1}
                      value={line.units}
                      onChange={(e) => updateLine(idx, 'units', Math.max(1, Number(e.target.value) || 1))}
                      className="w-16 rounded-lg border border-slate-800 bg-slate-950/80 px-2 py-1.5 font-mono text-xs text-slate-200 outline-none focus:border-cyan-500"
                    />
                  </td>
                  <td className="py-2 pr-2">
                    <input
                      value={line.modifiers.join(', ')}
                      placeholder="e.g. 59, XE"
                      onChange={(e) =>
                        updateLine(
                          idx,
                          'modifiers',
                          e.target.value
                            .split(',')
                            .map((s) => s.trim().toUpperCase())
                            .filter(Boolean),
                        )
                      }
                      className="w-28 rounded-lg border border-slate-800 bg-slate-950/80 px-2 py-1.5 font-mono text-xs text-amber-200 placeholder-slate-600 outline-none focus:border-cyan-500"
                    />
                  </td>
                  <td className="py-2 text-right">
                    <button
                      onClick={() => removeLine(idx)}
                      disabled={lines.length <= 1}
                      className="rounded-lg p-1.5 text-slate-500 transition hover:bg-rose-500/10 hover:text-rose-400 disabled:opacity-30"
                      title="Remove line"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {error && (
          <div className="mt-4 flex items-center gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-200">
            <AlertCircle className="h-4 w-4 shrink-0 text-rose-400" />
            {error}
          </div>
        )}
      </div>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <div
          className={`rounded-2xl border border-slate-800/80 bg-slate-900/70 p-5 ${
            selectedEdit ? 'lg:col-span-7' : 'lg:col-span-12'
          }`}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-semibold text-slate-100">Audit Verdict &amp; Fired Edits</h3>
            {result && (
              <div className="flex items-center gap-2 text-xs">
                {result.snapshot_version != null && (
                  <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-slate-300">
                    snapshot v{result.snapshot_version}
                  </span>
                )}
                {result.elapsed_ms != null && (
                  <span className="font-mono text-slate-400">
                    {Number(result.elapsed_ms).toFixed(2)} ms
                  </span>
                )}
              </div>
            )}
          </div>

          {!result ? (
            <div className="mt-4 rounded-xl border border-dashed border-slate-800 bg-slate-950/40 p-8 text-center text-xs text-slate-500">
              Click <strong className="text-slate-300">Audit Encounter</strong> to evaluate the claim lines against the active CMS NCCI snapshot and custom rules.
            </div>
          ) : firedEdits.length === 0 ? (
            <div className="mt-4 flex items-center gap-3 rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-4 text-sm text-emerald-200">
              <CheckCircle2 className="h-5 w-5 shrink-0 text-emerald-400" />
              <div>
                <div className="font-semibold">Clean Encounter — 0 Edits Fired</div>
                <p className="text-xs text-emerald-200/80">
                  No PTP, MUE, or custom rule violations detected for this encounter.
                </p>
              </div>
            </div>
          ) : (
            <div className="mt-4 space-y-3">
              {firedEdits.map((edit, idx) => {
                const isSelected = selectedEdit === edit
                return (
                  <div
                    key={`${edit.rule_id}-${idx}`}
                    className={`rounded-xl border p-4 transition ${
                      isSelected
                        ? 'border-indigo-500/60 bg-indigo-500/10'
                        : 'border-amber-500/25 bg-slate-950/60 hover:border-amber-500/40'
                    }`}
                  >
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-xs font-bold text-cyan-300">
                          {edit.rule_id}
                        </span>
                        <span className="rounded bg-amber-500/15 px-2 py-0.5 text-[10px] font-semibold uppercase text-amber-300">
                          {edit.edit_type}
                        </span>
                        <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-[10px] text-slate-300">
                          {edit.cms_table_version}
                        </span>
                        <span className="rounded bg-slate-800 px-2 py-0.5 text-[10px] text-slate-400">
                          {edit.claim_setting}
                        </span>
                      </div>

                      <button
                        onClick={() => void handleInvestigate(edit)}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-2.5 py-1 text-[11px] font-semibold text-indigo-200 transition hover:bg-indigo-500/25"
                      >
                        <Sparkles className="h-3 w-3" />
                        Investigate with Gemini Copilot
                      </button>
                    </div>

                    <p className="mt-2.5 text-xs leading-relaxed text-slate-200">
                      {edit.explanation}
                    </p>
                  </div>
                )
              })}
            </div>
          )}
        </div>

        {selectedEdit && (
          <div className="rounded-2xl border border-indigo-500/30 bg-slate-900/90 p-5 lg:col-span-5">
            <div className="flex items-start justify-between gap-2">
              <div className="flex items-center gap-2">
                <Sparkles className="h-4 w-4 text-indigo-400" />
                <h3 className="text-sm font-semibold text-slate-100">AI Deep-Dive Investigation</h3>
              </div>
              <button
                onClick={() => {
                  setSelectedEdit(null)
                  setInvestigation(null)
                }}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-200"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px]">
              <span className="font-mono text-cyan-300">{selectedEdit.rule_id}</span>
              {verdict && (
                <span
                  className={`rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${
                    verdict === 'APPROVE'
                      ? 'bg-emerald-500/20 text-emerald-300'
                      : verdict === 'DENY'
                        ? 'bg-rose-500/20 text-rose-300'
                        : 'bg-amber-500/20 text-amber-300'
                  }`}
                >
                  {verdict}
                  {investigation?.confidence != null
                    ? ` · ${(investigation.confidence * 100).toFixed(0)}%`
                    : ''}
                </span>
              )}
              {investigation?.backend && (
                <span className="rounded-full border border-indigo-500/40 bg-indigo-500/15 px-2 py-0.5 font-mono text-indigo-300">
                  {investigation.backend}
                  {investigation.model ? ` (${investigation.model})` : ''}
                </span>
              )}
              {investigation?.tool_calls_used != null && (
                <span className="rounded-full border border-slate-700 bg-slate-800 px-2 py-0.5 font-mono text-slate-300">
                  tools: {investigation.tool_calls_used}
                </span>
              )}
            </div>

            {investigating ? (
              <div className="mt-6 flex items-center gap-2 text-xs text-slate-400">
                <span className="h-2 w-2 animate-ping rounded-full bg-indigo-400" />
                Analyzing encounter context &amp; Policy RAG citations...
              </div>
            ) : investigation ? (
              <div className="mt-4 space-y-3 text-xs leading-relaxed text-slate-200">
                <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3.5 whitespace-pre-wrap">
                  {investigation.analysis ??
                    investigation.explanation ??
                    investigation.summary ??
                    JSON.stringify(investigation, null, 2)}
                </div>

                {actions.length > 0 && (
                  <div>
                    <div className="mb-1.5 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                      Recommended Actions
                    </div>
                    <ul className="space-y-1 text-slate-300">
                      {actions.map((rec, i) => (
                        <li key={i} className="flex items-start gap-2">
                          <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-cyan-400" />
                          <span>{rec}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}

                {investigation.citations && investigation.citations.length > 0 && (
                  <div>
                    <div className="mb-1.5 flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                      <BookOpen className="h-3 w-3 text-cyan-400" />
                      Policy RAG Citations
                    </div>
                    <div className="space-y-2">
                      {investigation.citations.map((cit, i) =>
                        typeof cit === 'string' ? (
                          <span
                            key={i}
                            className="mr-1.5 inline-block rounded border border-slate-800 bg-slate-950 px-2 py-0.5 font-mono text-[10px] text-slate-400"
                          >
                            {cit}
                          </span>
                        ) : (
                          <CitationCard key={i} citation={cit} />
                        ),
                      )}
                    </div>
                  </div>
                )}
              </div>
            ) : null}
          </div>
        )}
      </div>
    </div>
  )
}

function CitationCard({ citation }: { citation: PolicyCitation }) {
  return (
    <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-2.5 text-[11px]">
      <div className="flex flex-wrap items-center justify-between gap-1.5">
        <span className="font-semibold text-cyan-300">
          {citation.title ?? citation.doc_id ?? 'Policy Reference'}
        </span>
        {citation.effective_quarter && (
          <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-400">
            {citation.effective_quarter}
          </span>
        )}
      </div>
      {citation.section && <div className="mt-0.5 text-[10px] text-slate-400">{citation.section}</div>}
      {citation.excerpt && (
        <p className="mt-1 line-clamp-3 text-[11px] leading-snug text-slate-300">
          {citation.excerpt}
        </p>
      )}
    </div>
  )
}
