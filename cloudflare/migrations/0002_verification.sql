CREATE TABLE verification_runs (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
  contract_id TEXT NOT NULL,
  claim_id TEXT NOT NULL UNIQUE,
  created_by TEXT NOT NULL,
  result_status TEXT NOT NULL CHECK (result_status IN ('PROVED_SCOPED','DISPROVED','UNKNOWN')),
  result_json TEXT NOT NULL CHECK (json_valid(result_json)),
  content_hash TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX verification_runs_tenant_created ON verification_runs(tenant_id, created_at DESC);
CREATE TABLE verification_exports (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
  run_id TEXT NOT NULL REFERENCES verification_runs(id) ON DELETE CASCADE,
  format TEXT NOT NULL CHECK (format IN ('json','markdown','csv')),
  content TEXT NOT NULL,
  sha256 TEXT NOT NULL
);
