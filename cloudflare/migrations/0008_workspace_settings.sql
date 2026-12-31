-- Per-workspace settings (selected LLM model).

CREATE TABLE workspace_settings (
  tenant_id TEXT PRIMARY KEY REFERENCES workspaces(id) ON DELETE CASCADE,
  llm_model TEXT NOT NULL DEFAULT 'deepseek-flash' CHECK (llm_model IN ('deepseek-flash','deepseek-v4-pro')),
  updated_by TEXT NOT NULL,
  updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
