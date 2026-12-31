-- Allow 'auto' privacy mode (automatic Privacy Shield redaction before LLM calls) on existing databases.

CREATE TABLE privacy_decisions_new (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
  run_id TEXT,
  mode TEXT NOT NULL CHECK (mode IN ('auto','private','typed_projection','external_chat')),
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

INSERT INTO privacy_decisions_new (
  id, tenant_id, run_id, mode, policy_version, classification, provider,
  decision, egress_allowed, reason_codes_json, detector_hits_json, payload_sha256, created_at
)
SELECT
  id, tenant_id, run_id, mode, policy_version, classification, provider,
  decision, egress_allowed, reason_codes_json, detector_hits_json, payload_sha256, created_at
FROM privacy_decisions;

DROP TABLE privacy_decisions;
ALTER TABLE privacy_decisions_new RENAME TO privacy_decisions;
CREATE INDEX privacy_decisions_tenant_created ON privacy_decisions(tenant_id, created_at DESC);
