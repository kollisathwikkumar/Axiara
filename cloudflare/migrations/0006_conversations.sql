-- Persistent per-user, per-workspace conversation threads and message history (ChatGPT/Claude style).

CREATE TABLE conversations (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
  user_id TEXT NOT NULL,
  title TEXT NOT NULL CHECK (length(title) >= 1 AND length(title) <= 120),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX conversations_tenant_user_updated
  ON conversations(tenant_id, user_id, updated_at DESC);

CREATE TABLE conversation_messages (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
  conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
  seq INTEGER NOT NULL CHECK (seq >= 1),
  prompt TEXT NOT NULL,
  attachment_name TEXT,
  run_id TEXT,
  response_json TEXT NOT NULL CHECK (json_valid(response_json)),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  UNIQUE (conversation_id, seq)
);
CREATE INDEX conversation_messages_tenant_conv_seq
  ON conversation_messages(tenant_id, conversation_id, seq ASC);
