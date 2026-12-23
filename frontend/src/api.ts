import type {
  AnalyticsResponse,
  ClaimLineInput,
  CompileRuleResponse,
  ConflictReport,
  CustomRuleSpec,
  EngineStatusResponse,
  EvaluateClaimsResponse,
  FiredEdit,
  InvestigateResponse,
  RagSearchResponse,
  RagStatusResponse,
  RuleDiffResponse,
  RuleVersionRecord,
  SimulationReport,
  StreamRunResponse,
} from './types'

const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined)?.replace(/\/+$/, '') ?? ''

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${API_BASE}${path}`
  const res = await fetch(url, {
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers ?? {}),
    },
    ...init,
  })

  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`
    try {
      const data = await res.json()
      if (data && typeof data === 'object' && 'detail' in data) {
        detail = typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail)
      }
    } catch {
      const text = await res.text().catch(() => '')
      if (text) detail = text
    }
    throw new Error(detail)
  }

  return res.json() as Promise<T>
}

export const api = {
  getHealth: () => request<{ status: string }>('/health'),

  getStatus: () => request<EngineStatusResponse>('/api/status'),

  hotReloadQuarter: (quarter: string) =>
    request<Record<string, unknown>>(`/api/reload/${encodeURIComponent(quarter)}`, {
      method: 'POST',
    }),

  runStreamAudit: (limit: number) =>
    request<StreamRunResponse>('/api/stream/run', {
      method: 'POST',
      body: JSON.stringify({ limit, max_lines: limit, sample_size: limit }),
    }),

  evaluateClaims: (lines: ClaimLineInput[]) =>
    request<EvaluateClaimsResponse>('/api/claims/evaluate', {
      method: 'POST',
      body: JSON.stringify({ lines }),
    }),

  investigateEdit: (edit: FiredEdit, encounterLines: ClaimLineInput[], payer = 'medicare') =>
    request<InvestigateResponse>('/api/investigate', {
      method: 'POST',
      body: JSON.stringify({
        edit,
        fired_edit: edit,
        encounter_lines: encounterLines,
        lines: encounterLines,
        payer,
      }),
    }),

  getAnalytics: () => request<AnalyticsResponse>('/api/analytics'),

  getRagStatus: () => request<RagStatusResponse>('/api/rag/status'),

  reindexRag: () =>
    request<RagStatusResponse>('/api/rag/reindex', {
      method: 'POST',
    }),

  searchRag: (params: {
    query: string
    claim_setting?: string
    payer?: string
    effective_quarter?: string
    top_k?: number
  }) =>
    request<RagSearchResponse>('/api/rag/search', {
      method: 'POST',
      body: JSON.stringify(params),
    }),

  compileRule: (text: string) =>
    request<CompileRuleResponse>('/api/rules/compile', {
      method: 'POST',
      body: JSON.stringify({ text, prompt: text, natural_language: text }),
    }),

  checkConflicts: (rule: CustomRuleSpec) =>
    request<ConflictReport>('/api/rules/check-conflicts', {
      method: 'POST',
      body: JSON.stringify({ rule, spec: rule }),
    }),

  simulateRule: (rule: CustomRuleSpec, sampleSize = 50000) =>
    request<SimulationReport>('/api/rules/simulate', {
      method: 'POST',
      body: JSON.stringify({ rule, spec: rule, sample_size: sampleSize, limit: sampleSize }),
    }),

  createRule: (rule: CustomRuleSpec, changeNote = 'Created via Smart Rule Studio') =>
    request<RuleVersionRecord>('/api/rules', {
      method: 'POST',
      body: JSON.stringify({ rule, spec: rule, change_note: changeNote }),
    }),

  listRules: () => request<RuleVersionRecord[] | { rules: RuleVersionRecord[] }>('/api/rules'),

  getRuleHistory: (ruleId: string) =>
    request<RuleVersionRecord[] | { history: RuleVersionRecord[] }>(
      `/api/rules/${encodeURIComponent(ruleId)}/history`,
    ),

  diffRuleVersions: (ruleId: string, v1: number, v2: number) =>
    request<RuleDiffResponse>(
      `/api/rules/${encodeURIComponent(ruleId)}/diff?v1=${encodeURIComponent(v1)}&v2=${encodeURIComponent(v2)}`,
    ),

  publishRule: (ruleId: string, version?: number) =>
    request<Record<string, unknown>>(`/api/rules/${encodeURIComponent(ruleId)}/publish`, {
      method: 'POST',
      body: JSON.stringify(version != null ? { version } : {}),
    }),

  rollbackRule: (ruleId: string, targetVersion: number) =>
    request<Record<string, unknown>>(`/api/rules/${encodeURIComponent(ruleId)}/rollback`, {
      method: 'POST',
      body: JSON.stringify({ version: targetVersion, target_version: targetVersion }),
    }),
}

export function getApiBaseLabel(): string {
  return API_BASE || '/api (proxied -> 127.0.0.1:8000)'
}
