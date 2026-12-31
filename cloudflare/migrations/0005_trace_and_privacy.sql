-- Persisted contracts, claims, evidence, lineage edges, monotonic run_events, and payload-free privacy decisions.

CREATE TABLE contracts (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
  version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
  title TEXT NOT NULL,
  adapter TEXT NOT NULL CHECK (adapter IN ('algebra','sql')),
  classification TEXT NOT NULL DEFAULT 'unclassified'
    CHECK (classification IN ('public','internal','confidential','restricted','unclassified')),
  spec_json TEXT NOT NULL CHECK (json_valid(spec_json)),
  spec_hash TEXT NOT NULL,
  assumptions_json TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(assumptions_json)),
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX contracts_tenant_created ON contracts(tenant_id, created_at DESC);

CREATE TABLE claims (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
  run_id TEXT NOT NULL REFERENCES verification_runs(id) ON DELETE CASCADE,
  contract_id TEXT NOT NULL REFERENCES contracts(id) ON DELETE RESTRICT,
  contract_version INTEGER NOT NULL DEFAULT 1,
  claim_key TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('PROVED_SCOPED','TESTED_SNAPSHOT','DISPROVED','UNKNOWN','REJECTED')),
  reason_code TEXT NOT NULL,
  checker_version TEXT NOT NULL,
  scope_ref TEXT NOT NULL,
  predicate TEXT NOT NULL,
  canonical_repr_json TEXT NOT NULL CHECK (json_valid(canonical_repr_json)),
  is_stale INTEGER NOT NULL DEFAULT 0 CHECK (is_stale IN (0,1)),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX claims_tenant_run ON claims(tenant_id, run_id);

CREATE TABLE evidence_records (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
  run_id TEXT NOT NULL REFERENCES verification_runs(id) ON DELETE CASCADE,
  claim_id TEXT NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
  evidence_kind TEXT NOT NULL,
  content_hash TEXT NOT NULL,
  manifest_signature TEXT,
  is_stale INTEGER NOT NULL DEFAULT 0 CHECK (is_stale IN (0,1)),
  payload_json TEXT NOT NULL CHECK (json_valid(payload_json)),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX evidence_records_tenant_claim ON evidence_records(tenant_id, claim_id);

CREATE TABLE lineage_edges (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
  parent_id TEXT NOT NULL,
  parent_kind TEXT NOT NULL,
  child_id TEXT NOT NULL,
  child_kind TEXT NOT NULL,
  relation TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX lineage_edges_tenant_child ON lineage_edges(tenant_id, child_id);
CREATE INDEX lineage_edges_tenant_parent ON lineage_edges(tenant_id, parent_id);

CREATE TABLE run_events (
  run_id TEXT NOT NULL REFERENCES verification_runs(id) ON DELETE CASCADE,
  tenant_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
  sequence_number INTEGER NOT NULL CHECK (sequence_number >= 1),
  event_type TEXT NOT NULL,
  safe_event_data TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(safe_event_data)),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  PRIMARY KEY (run_id, sequence_number)
);
CREATE INDEX run_events_tenant_run_seq ON run_events(tenant_id, run_id, sequence_number ASC);

CREATE TABLE privacy_decisions (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
  run_id TEXT,
  mode TEXT NOT NULL CHECK (mode IN ('private','typed_projection','external_chat')),
  policy_version INTEGER NOT NULL DEFAULT 0,
  classification TEXT NOT NULL
    CHECK (classification IN ('public','internal','confidential','restricted','unclassified')),
  provider TEXT NOT NULL DEFAULT 'none',
  decision TEXT NOT NULL,
  egress_allowed INTEGER NOT NULL DEFAULT 0 CHECK (egress_allowed IN (0,1)),
  reason_codes_json TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(reason_codes_json)),
  detector_hits_json TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(detector_hits_json)),
  payload_sha256 TEXT,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX privacy_decisions_tenant_created ON privacy_decisions(tenant_id, created_at DESC);
