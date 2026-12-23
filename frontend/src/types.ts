export type ClaimSetting = 'practitioner' | 'hospital' | 'dme'

export type RuleType =
  | 'PTP_PAIR'
  | 'MUE_LIMIT'
  | 'MODIFIER_REQUIRED'
  | 'CODE_EXCLUSION'

export interface ClaimLineInput {
  line_id: string
  line_num?: number
  beneficiary_id: string
  provider_id: string
  claim_id: string
  dos: number // YYYYMMDD
  claim_setting: ClaimSetting
  hcpcs_code: string
  units: number
  modifiers: string[]
}

export interface FiredEdit {
  line_id?: string
  line_num?: number
  claim_id?: string
  beneficiary_id?: string
  provider_id?: string
  dos?: number
  quarter?: string
  hcpcs_code?: string
  paired_code?: string | null
  rule_id: string
  cms_table_version: string
  claim_setting: string
  edit_type: string
  action?: string
  severity?: string
  modifier_indicator?: number | string | null
  mue_limit?: number | null
  mue_value?: number | null
  mai?: number | string | null
  submitted_units?: number | null
  total_units?: number | null
  explanation: string
}

export interface PolicyCitation {
  doc_id?: string
  title?: string
  section?: string
  excerpt?: string
  payer?: string
  claim_setting?: string
  effective_quarter?: string
  score?: number
  source_file?: string
}

export interface RagStatusResponse {
  backend?: string
  index_backend?: string
  status?: string
  document_count?: number
  chunk_count?: number
  policy_files?: number
  embedding_model?: string
  collection?: string
  qdrant_path?: string
  [key: string]: unknown
}

export interface RagSearchResponse {
  backend?: string
  query?: string
  results?: PolicyCitation[]
  citations?: PolicyCitation[]
  count?: number
  [key: string]: unknown
}

export interface AnalyticsResponse {
  snapshot_version?: number
  active_quarters?: string[]
  loaded_quarters?: string[]
  active_rule_count?: number
  custom_rule_count?: number
  total_rules?: number
  quarter_routing?: Record<string, number>
  edit_type_breakdown?: Record<string, number>
  recent_reloads?: ReloadEvent[]
  reload_history?: ReloadEvent[]
  rag_status?: RagStatusResponse
  telemetry?: Record<string, unknown>
  [key: string]: unknown
}

export interface ReloadEvent {
  quarter?: string
  snapshot_version?: number
  elapsed_ms?: number
  elapsed_s?: number
  timestamp?: string
  status?: string
  ptp_rows?: number
  mue_rows?: number
  custom_rules?: number
  message?: string
  [key: string]: unknown
}

export interface EngineStatusResponse {
  status?: string
  active_quarters?: string[]
  loaded_quarters?: string[]
  staged_quarters?: string[]
  snapshot_version?: number
  active_rule_count?: number
  custom_rule_count?: number
  reload_history?: ReloadEvent[]
  reload_events?: ReloadEvent[]
  telemetry?: Record<string, unknown>
  quarters?: Record<string, unknown>
  [key: string]: unknown
}

export interface StreamRunResponse {
  lines_processed?: number
  total_lines?: number
  elapsed_s?: number
  throughput_lps?: number
  lines_per_sec?: number
  fired_edits?: number
  fired_edits_count?: number
  dropped_lines?: number
  quarter_routing?: Record<string, number>
  quarter_breakdown?: Record<string, number>
  edit_type_breakdown?: Record<string, number>
  reload_events?: ReloadEvent[]
  sample_edits?: FiredEdit[]
  snapshot_version_start?: number
  snapshot_version_end?: number
  [key: string]: unknown
}

export interface CustomRuleSpec {
  rule_id: string
  name?: string
  status?: string
  description?: string
  rationale?: string
  action?: string
  rule_type: RuleType | string
  setting?: string
  claim_setting?: string
  settings?: string[]
  effective_date?: number
  deletion_date?: number
  col1_code?: string | null
  col2_code?: string | null
  hcpcs_code?: string | null
  modifier_indicator?: number | null
  mue_value?: number | null
  mai?: number | null
  required_modifiers?: string[]
  excluded_codes?: string[]
  bypass_modifiers?: string[]
  active?: boolean
  version?: number
  source_text?: string
  compiler_backend?: string
  natural_language?: string
  [key: string]: unknown
}

export interface CompileRuleResponse {
  backend?: string
  compiler_backend?: string
  dsl?: CustomRuleSpec
  rule?: CustomRuleSpec
  warnings?: string[]
  raw_response?: unknown
  [key: string]: unknown
}

export interface ConflictItem {
  conflict_type?: string
  type?: string
  severity?: string
  source?: string
  existing_rule_id?: string
  message?: string
  description?: string
  details?: Record<string, unknown>
  [key: string]: unknown
}

export interface ConflictReport {
  rule_id?: string
  has_conflicts?: boolean
  has_blocking_conflicts?: boolean
  conflicts?: ConflictItem[]
  duplicates?: ConflictItem[]
  warnings?: ConflictItem[] | string[]
  checked_against?: Record<string, unknown>
  summary?: string
  [key: string]: unknown
}

export interface SimulationReport {
  rule_id?: string
  sample_size?: number
  lines_evaluated?: number
  before_edit_count?: number
  after_edit_count?: number
  before_count?: number
  after_count?: number
  before_edits?: number
  after_edits?: number
  delta?: number
  delta_count?: number
  delta_pct?: number
  newly_fired_count?: number
  suppressed_count?: number
  top_affected_codes?: Array<{ code?: string; hcpcs_code?: string; count?: number; delta?: number }>
  samples_newly_fired?: FiredEdit[]
  samples_suppressed?: FiredEdit[]
  sample_new_edits?: FiredEdit[]
  sample_suppressed_edits?: FiredEdit[]
  sample_edits?: FiredEdit[]
  elapsed_ms?: number
  elapsed_s?: number
  [key: string]: unknown
}

export interface RuleVersionRecord {
  rule_id: string
  version: number
  status?: string
  is_active?: boolean
  active?: boolean
  created_at?: string
  updated_at?: string
  created_by?: string
  change_note?: string
  spec?: CustomRuleSpec
  rule_spec?: CustomRuleSpec
  dsl?: CustomRuleSpec
  natural_language?: string
  rule_type?: string
  description?: string
  [key: string]: unknown
}

export interface RuleDiffResponse {
  rule_id?: string
  v1?: number
  v2?: number
  diff?: Record<string, unknown>
  changes?: Array<{ field: string; before: unknown; after: unknown }>
  [key: string]: unknown
}

export interface EvaluateClaimsResponse {
  fired_edits: FiredEdit[]
  lines_evaluated?: number
  elapsed_ms?: number
  snapshot_version?: number
  quarters_used?: string[]
  [key: string]: unknown
}

export interface InvestigateResponse {
  claim_id?: string
  verdict?: 'APPROVE' | 'REVIEW' | 'DENY' | string
  confidence?: number
  backend?: string
  model?: string
  tool_calls_used?: number
  explanation?: string
  analysis?: string
  summary?: string
  recommended_actions?: string[]
  recommendations?: string[]
  citations?: Array<PolicyCitation | string>
  deterministic_edits?: FiredEdit[]
  raw?: unknown
  [key: string]: unknown
}
