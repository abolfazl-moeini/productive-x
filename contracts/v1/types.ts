// Generated from Pydantic contracts by scripts/gen_contracts.py — do not edit.

export interface approval {
  schema_version?: unknown;
  approval_id: string;
  job_id: string;
  plan_hash: string;
  principal_id: string;
  approved_at: string;
  expires_at: string;
}

export interface baseconfig {
  schema_version?: unknown;
  browser?: unknown;
  sources?: unknown;
  decision?: unknown;
  concurrency?: unknown;
  service?: unknown;
  dashboard?: unknown;
  principal_id?: string;
}

export interface capabilityreport {
  schema_version?: unknown;
  component_id: string;
  adapter: string;
  revision: string;
  healthy?: boolean;
  capabilities?: string;
}

export interface dashboardopenresult {
  schema_version?: unknown;
  origin: string;
  route: string;
  handoff: string;
}

export interface decisionrequest {
  schema_version?: unknown;
  request_id: string;
  items: unknown[];
  candidates?: unknown[];
}

export interface decisionresult {
  schema_version?: unknown;
  request_id: string;
  results: unknown[];
}

export interface deliveryresult {
  schema_version?: unknown;
  status: unknown;
  reason_code: string;
  next_retry_at_ms?: number;
}

export interface domainevent {
  schema_version?: unknown;
  event_id: string;
  sequence: number;
  kind: string;
  job_id: string;
  job_version: number;
  occurred_at_ms: number;
  payload?: string;
}

export interface errorbody {
  code: string;
  retryable?: boolean;
  safe_message: string;
  correlation_id: string;
}

export interface executionplan {
  schema_version?: unknown;
  job_id: string;
  proposal_id: string;
  principal_id: string;
  source_id: string;
  source_revision: number;
  item_id: string;
  item_revision: number;
  playbook_id: string;
  action_id: string;
  playbook_revision: number;
  runner_id: string;
  runner_revision: number;
  executable: string;
  argv: string;
  stdin_mode?: unknown;
  workspace: string;
  input: string;
  input_digest: string;
  observation_digest: string;
  limits?: string;
  capabilities?: string;
  secret_refs?: string;
  policy_version: number;
  plan_hash: string;
  created_at: string;
}

export interface helloresult {
  schema_version?: unknown;
  server_version: string;
  principal_id: string;
  dashboard_origin?: string;
}

export interface jobsubmit {
  schema_version?: unknown;
  proposal_id: string;
  idempotency_key: string;
  input: string;
}

export interface jobview {
  schema_version?: unknown;
  job_id: string;
  status: unknown;
  version: number;
  plan_hash: string;
  summary?: string;
  created_at_ms: number;
  updated_at_ms: number;
}

export interface playbook {
  schema_version?: unknown;
  id: string;
  revision: number;
  priority: number;
  enabled?: boolean;
  description?: string;
  match: unknown;
  actions: string;
}

export interface proposal {
  schema_version?: unknown;
  proposal_id: string;
  principal_id: string;
  source_id: string;
  source_revision: number;
  item_id: string;
  item_revision: number;
  playbook_id: string;
  action_id: string;
  playbook_revision: number;
  input: string;
  created_at: string;
  expires_at: string;
}

export interface pushenvelope {
  v?: unknown;
  op: string;
  cursor: number;
  body?: string;
}

export interface requestenvelope {
  v?: unknown;
  request_id: string;
  op: string;
  body?: string;
}

export interface responseenvelope {
  v?: unknown;
  request_id?: string;
  result?: string;
  error?: unknown;
}

export interface runhandle {
  schema_version?: unknown;
  attempt_id: string;
  external_id?: string;
}

export interface runnerfile {
  schema_version?: unknown;
  runners?: string;
}

export interface sourceitem {
  schema_version?: unknown;
  source_id: string;
  source_revision: number;
  item_id: string;
  revision: number;
  observed_at: string;
  text: string;
  links?: string;
  relations?: unknown[];
  attributes?: string;
}

export interface sourceprofile {
  schema_version?: unknown;
  id: string;
  revision: number;
  adapter?: unknown;
  enabled?: boolean;
  origins: string;
  path_prefixes?: string;
  capture?: unknown;
  selectors: unknown;
}

export interface subscriberfile {
  schema_version?: unknown;
  subscribers?: string;
}

export interface toolsfile {
  schema_version?: unknown;
  tools?: string;
}

export interface turnresult {
  schema_version?: unknown;
  status: unknown;
  exit_code?: number;
  stdout_redacted?: string;
  stderr_redacted?: string;
  artifacts?: unknown[];
  error_code?: string;
}
