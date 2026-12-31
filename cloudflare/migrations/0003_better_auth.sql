CREATE TABLE "user" (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
  emailVerified INTEGER NOT NULL DEFAULT 0, image TEXT,
  createdAt DATETIME NOT NULL, updatedAt DATETIME NOT NULL
);
CREATE TABLE "session" (
  id TEXT PRIMARY KEY, expiresAt DATETIME NOT NULL, token TEXT NOT NULL UNIQUE,
  createdAt DATETIME NOT NULL, updatedAt DATETIME NOT NULL, ipAddress TEXT, userAgent TEXT,
  userId TEXT NOT NULL REFERENCES "user"(id) ON DELETE CASCADE
);
CREATE INDEX session_user ON "session"(userId);
CREATE TABLE account (
  id TEXT PRIMARY KEY, accountId TEXT NOT NULL, providerId TEXT NOT NULL,
  userId TEXT NOT NULL REFERENCES "user"(id) ON DELETE CASCADE,
  accessToken TEXT, refreshToken TEXT, idToken TEXT, accessTokenExpiresAt DATETIME,
  refreshTokenExpiresAt DATETIME, scope TEXT, password TEXT,
  createdAt DATETIME NOT NULL, updatedAt DATETIME NOT NULL
);
CREATE INDEX account_user ON account(userId);
CREATE UNIQUE INDEX account_provider ON account(providerId,accountId);
CREATE TABLE verification (
  id TEXT PRIMARY KEY, identifier TEXT NOT NULL, value TEXT NOT NULL,
  expiresAt DATETIME NOT NULL, createdAt DATETIME, updatedAt DATETIME
);
CREATE INDEX verification_identifier ON verification(identifier);
CREATE TABLE rateLimit (
  id TEXT PRIMARY KEY, key TEXT NOT NULL UNIQUE, count INTEGER NOT NULL, lastRequest INTEGER NOT NULL
);
CREATE TABLE auth_invites (
  token_hash TEXT PRIMARY KEY, email TEXT NOT NULL, legacy_user_id TEXT,
  expires_at INTEGER NOT NULL, consumed_at INTEGER
);
