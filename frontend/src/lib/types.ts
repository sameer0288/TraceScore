// Shapes returned by the API (see backend/app/routers). Only fields the UI uses are typed.
export type Role = 'super_admin' | 'org_admin' | 'quality_manager' | 'reviewer' | 'support_agent'

export interface User {
  id: number
  org_id: number | null
  email: string
  name: string
  role: Role
  is_active: boolean
}

export interface Org {
  id: number
  name: string
  slug: string
  industry: string | null
  settings: { gate: Record<string, number>; review_sample_rate: number; regression_schedule?: { dataset_id: number; interval_hours: number } }
  created_at: string
}

export interface Page<T> {
  total: number
  items: T[]
}

export interface Message {
  id: number
  seq: number
  speaker_role: 'agent' | 'customer' | 'system'
  speaker_name: string | null
  text: string
  ts: string | null
}

export interface Conversation {
  id: number
  external_id: string | null
  channel: 'phone' | 'email' | 'chat'
  subject: string | null
  customer_name: string | null
  agent_id: number | null
  agent_name: string | null
  started_at: string | null
  source_format: string
  is_reference: boolean
  created_at: string
  message_count: number
  messages?: Message[]
}

export interface Score {
  id: number
  criterion_key: string
  criterion_name: string
  weight: number
  ai_score: number
  ai_percent: number
  passed: boolean
  human_score: number | null
  explanation: string
  excerpts: { message_index: number; quote: string; verified: boolean }[]
  citations: string[]
}

export interface Finding {
  id: number
  kind: 'claim' | 'injection' | 'validation'
  text: string
  message_index: number | null
  verdict: 'verified' | 'contradicted' | 'unsupported' | 'insufficient_evidence' | null
  policy_violation: boolean
  category: string | null
  explanation: string | null
  citations: string[]
  human_decision: 'approved' | 'rejected' | null
  human_note: string | null
}

export interface Evidence {
  ref: string
  chunk_id: number
  document_id: number
  title: string
  doc_type: string
  section: string | null
  text: string
  similarity: number
}

export interface TraceStage {
  stage: string
  attempt: number
  status: 'ok' | 'error'
  ms: number
  started_at: string
  detail: Record<string, unknown>
}

export interface Evaluation {
  id: number
  execution_id: string
  conversation_id: number
  config_id: number | null
  prompt_version_id: number
  criteria_version_id: number
  provider: string
  model: string
  model_used: string | null
  purpose: 'production' | 'playground' | 'regression'
  status: 'queued' | 'running' | 'completed' | 'failed' | 'cancelled'
  overall_score: number | null
  passed: boolean | null
  has_violation: boolean | null
  injection_detected: boolean
  evidence_status: 'sufficient' | 'weak' | 'none' | null
  needs_review: boolean
  review_status: 'none' | 'pending' | 'approved' | 'rejected'
  human_overall_score: number | null
  human_passed: boolean | null
  error_code: string | null
  error_message: string | null
  latency_ms: number | null
  input_tokens: number
  output_tokens: number
  cost_usd: number
  batch_id: string | null
  regression_run_id: number | null
  created_at: string
  completed_at: string | null
  conversation_subject: string | null
  channel: string | null
  agent_name: string | null
  prompt_label: string | null
  criteria_label: string | null
}

export interface EvaluationDetail extends Evaluation {
  result: {
    output: {
      summary: string
      customer_sentiment: string
      complaint_topics: string[]
      evidence_sufficient: boolean
      manipulation_attempt_detected: boolean
    }
    evidence: Evidence[]
    validation_issues: { type: string; where: string; detail: string }[]
    injection_hits: { message_index: number; pattern: string; snippet: string }[]
    score_reasons: string[]
    sampled_for_review: boolean
  } | null
  trace: TraceStage[]
  scores: Score[]
  findings: Finding[]
}

export interface Criterion {
  key: string
  name: string
  description: string
  weight: number
  pass_threshold: number
  mandatory: boolean
}

export interface CriteriaVersion {
  id: number
  name: string
  version: number
  description: string | null
  criteria: Criterion[]
  overall_pass_threshold: number
  status: 'draft' | 'published' | 'archived'
  created_at: string
  published_at: string | null
}

export interface PromptVersion {
  id: number
  name: string
  version: number
  system_prompt: string
  user_template: string
  notes: string | null
  status: 'draft' | 'published' | 'archived'
  created_at: string
  published_at: string | null
}

export interface ModelInfo {
  id: string
  provider: string
  label: string
  input_per_m: number
  output_per_m: number
  simulated: boolean
}

export interface EvalConfig {
  id: number
  name: string
  provider: string
  model: string
  fallback_model: string | null
  effort: string | null
  prompt_version_id: number
  criteria_version_id: number
  status: 'candidate' | 'production' | 'retired'
  created_at: string
  promoted_at: string | null
  prompt_label: string | null
  criteria_label: string | null
}

export interface Job {
  id: number
  kind: string
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled'
  attempts: number
  max_attempts: number
  run_after: string
  batch_id: string | null
  evaluation_id: number | null
  cancel_requested: boolean
  locked_by: string | null
  heartbeat_at: string | null
  last_error: string | null
  created_at: string
  finished_at: string | null
  payload: Record<string, unknown>
}

export interface KbDocument {
  id: number
  title: string
  doc_type: string
  filename: string | null
  status: 'active' | 'archived'
  created_at: string
  chunk_count: number
  content?: string
  chunks?: { id: number; chunk_index: number; section: string | null; text: string }[]
}

export interface SearchHit {
  chunk_id: number
  document_id: number
  document_title: string
  doc_type: string
  section: string | null
  text: string
  similarity: number
  keyword_rank: number
  score: number
}

export interface Dataset {
  id: number
  name: string
  description: string | null
  created_at: string
  item_count: number
}

export interface DatasetItem {
  id: number
  conversation_id: number
  label: string | null
  expected_compliant: boolean
  expected_score: number | null
  expected_violations: string[]
  expected_evidence: string | null
  notes: string | null
  subject: string | null
  channel: string | null
}

export interface RunMetrics {
  items: number
  completed: number
  failed: number
  failure_rate: number
  confusion: { tp: number; fp: number; fn: number; tn: number }
  accuracy: number
  violation_precision: number
  violation_recall: number
  f1: number
  score_mae: number | null
  category_recall: number | null
  human_agreement: number | null
  human_compared: number
  avg_latency_ms: number | null
  p95_latency_ms: number | null
  total_cost_usd: number
  cost_per_eval_usd: number | null
  avg_tokens: number | null
  rows: {
    item_id: number
    conversation_id: number
    label: string | null
    expected_compliant: boolean
    expected_score: number | null
    evaluation_id: number | null
    status: string
    predicted_violation?: boolean
    predicted_score?: number | null
    score_error?: number | null
    correct: boolean
  }[]
}

export interface GateCheck {
  metric: string
  value: number
  op: '>=' | '<='
  threshold: number
  passed: boolean
}

export interface RegressionRun {
  id: number
  dataset_id: number
  candidate_config_id: number
  baseline_config_id: number | null
  status: 'queued' | 'running' | 'completed' | 'failed'
  auto_promote: boolean
  triggered_by: string
  thresholds: Record<string, number>
  metrics: { candidate: RunMetrics; baseline: RunMetrics | null } | null
  gate: { passed: boolean; checks: GateCheck[]; failures: string[] } | null
  promoted: boolean
  error: string | null
  created_at: string
  finished_at: string | null
  dataset_name: string | null
  candidate_name: string | null
  baseline_name: string | null
}

export interface Alert {
  id: number
  kind: string
  severity: string
  message: string
  data: Record<string, unknown>
  is_read: boolean
  created_at: string
}
