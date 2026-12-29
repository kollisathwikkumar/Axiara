export type VerificationStatus =
  | "PROVED_SCOPED"
  | "TESTED_SNAPSHOT"
  | "DISPROVED"
  | "UNKNOWN"
  | "REJECTED"
  | "PENDING";

export type RunState =
  | "QUEUED"
  | "VALIDATING"
  | "NEEDS_REVIEW"
  | "RUNNING"
  | "VERIFYING"
  | "COMPLETED"
  | "REJECTED"
  | "FAILED"
  | "CANCELLED";

export interface SystemMeta {
  product: string;
  version: string;
  environment: string;
  components: {
    ai_engine: { name: string; provider: string; configured: boolean; mode: string; model: string };
    verification_engine: {
      name: string;
      adapters: string[];
      z3_version?: string;
      sympy_version?: string;
      sqlglot_version?: string;
      duckdb_version?: string;
    };
    evidence_system: { name: string; statuses: string[] };
    privacy_layer: { name: string; default_egress: string };
  };
}

export interface WorkspaceItem {
  id: string;
  slug: string;
  name: string;
  role: string;
  created_at: string;
}

export interface ClaimSummary {
  id: string;
  claim_key: string;
  status: VerificationStatus;
  reason_code: string;
  is_stale: boolean;
  checker_version: string;
  scope_ref: string;
  predicate: string;
}

export interface RunSummary {
  id: string;
  tenant_id: string;
  contract_id: string;
  parent_run_id: string | null;
  state: RunState;
  result_status: VerificationStatus;
  local_only: boolean;
  blocking_reason: string | null;
  repair_cycles_used: number;
  max_repair_cycles: number;
  cancel_requested: boolean;
  summary: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  claims?: ClaimSummary[];
}

export interface ContractItem {
  id: string;
  tenant_id: string;
  adapter: "algebra" | "sql";
  version: number;
  parent_id: string | null;
  title: string;
  canonical_spec: Record<string, unknown>;
  spec_hash: string;
  ambiguities: string[];
  classification: string;
  approval_state: string;
  approved_by: string | null;
  proposed_by: string;
  created_at: string;
}

export interface SourceItem {
  id: string;
  slug: string;
  name: string;
  connector_id: string;
  trust_state: string;
  origin_kind: string;
  license: string;
  created_at: string;
}

export interface SnapshotItem {
  id: string;
  source_version_id: string;
  sha256: string;
  schema_hash: string;
  row_count: number;
  approval_state: string;
  quality_report: {
    row_count: number;
    missing_counts: Record<string, number>;
    duplicate_key_count: number;
    anomaly_count: number;
    anomalies: string[];
    passed_strict_checks: boolean;
    has_conflicts: boolean;
  };
  origin_kind: string;
  invalidated?: boolean;
}

export interface PrivacyPolicy {
  version: number;
  allow_external_inference: boolean;
  allowed_classifications: string[];
  allow_exact_math_coefficients: boolean;
  allow_abstract_sql_schema: boolean;
  retention_days: number;
  updated_by?: string;
  created_at?: string;
}

export interface PrivacyPreviewResult {
  decision: string;
  egress_allowed: boolean;
  policy_version: number;
  classification: string;
  reason_codes: string[];
  detector_hits: string[];
  projected_payload: Record<string, unknown> | null;
}

export interface PrivacyDecisionItem {
  id: string;
  run_id: string | null;
  policy_version: number;
  classification: string;
  decision: string;
  egress_allowed: boolean;
  reason_codes: string[];
  detector_hits: string[];
  payload_sha256: string | null;
  created_at: string;
}

export interface AuditEventItem {
  id: string;
  actor_id: string;
  action: string;
  resource_type: string;
  resource_id: string;
  policy_version: string;
  correlation_id: string | null;
  safe_metadata: Record<string, unknown>;
  created_at: string;
}

export interface ClaimEvidenceResponse {
  claim: ClaimSummary & {
    run_id: string;
    scope_hash: string;
    canonical_repr: Record<string, unknown>;
    contract_version: number;
  };
  checks: Array<{
    id: string;
    obligation: string;
    status: VerificationStatus;
    reason_code: string;
    checker_version: string;
    duration_ms: number;
    details: Record<string, unknown>;
  }>;
  evidence: Array<{
    id: string;
    evidence_kind: string;
    content_hash: string;
    manifest_signature: string | null;
    is_stale: boolean;
    payload: Record<string, unknown>;
  }>;
  lineage: Array<{
    parent_id: string;
    parent_kind: string;
    child_id: string;
    child_kind: string;
    relation: string;
  }>;
}

export interface ExportResult {
  artifact_id: string;
  format: "json" | "markdown" | "csv";
  sha256: string;
  manifest_hash: string;
  manifest_signature: string;
  download_url: string;
  expires_at: number;
}

export class ApiError extends Error {
  status: number;
  reasonCode: string;
  correlationId?: string;
  details?: Record<string, unknown>;

  constructor(
    status: number,
    reasonCode: string,
    message: string,
    correlationId?: string,
    details?: Record<string, unknown>,
  ) {
    super(message);
    this.status = status;
    this.reasonCode = reasonCode;
    this.correlationId = correlationId;
    this.details = details;
  }
}

export const API_BASE = "/api/backend";

export async function apiFetch<T>(
  path: string,
  options: {
    method?: string;
    body?: unknown;
    token?: string | null;
    workspaceId?: string | null;
    headers?: Record<string, string>;
  } = {},
): Promise<T> {
  const headers: Record<string, string> = {
    ...(options.headers || {}),
  };
  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  if (options.token) {
    headers["Authorization"] = `Bearer ${options.token}`;
  }
  if (options.workspaceId) {
    headers["X-Workspace-Id"] = options.workspaceId;
  }

  const res = await fetch(`${API_BASE}${path}`, {
    method: options.method || "GET",
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
    cache: "no-store",
  });

  if (!res.ok) {
    let reason = `HTTP_${res.status}`;
    let message = `Request failed (${res.status})`;
    let corr: string | undefined;
    let details: Record<string, unknown> | undefined;
    try {
      const data = await res.json();
      reason = data.reason_code || reason;
      message = data.message || message;
      corr = data.correlation_id;
      details = data.details;
    } catch {
      // non-JSON error
    }
    throw new ApiError(res.status, reason, message, corr, details);
  }

  return (await res.json()) as T;
}

export function makeIdempotencyKey(prefix = "ui"): string {
  const rand =
    typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
      ? crypto.randomUUID().replace(/-/g, "").slice(0, 16)
      : Math.random().toString(36).slice(2, 18);
  return `${prefix}-${rand}`;
}
