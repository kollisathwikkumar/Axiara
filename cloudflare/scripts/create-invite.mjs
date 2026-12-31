// Run only from an administrator's authenticated Cloudflare CLI environment.
// Supply the legacy Access user ID only after verifying the email and identity.
import { randomBytes, createHash } from "node:crypto";
import { execFileSync } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

const [email, legacyId] = process.argv.slice(2);
if (!email || !/^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$/.test(email)
  || (legacyId && !/^[A-Za-z0-9_-]{1,128}$/.test(legacyId))) {
  console.error("Usage: node scripts/create-invite.mjs EMAIL [VERIFIED_LEGACY_USER_ID]");
  process.exit(1);
}
const code = randomBytes(48).toString("base64url");
const hash = createHash("sha256").update(code).digest("hex");
const expires = Date.now() + 7 * 86400_000;
const sql = `INSERT INTO auth_invites(token_hash,email,legacy_user_id,expires_at)
  VALUES ('${hash}','${email.toLowerCase()}',
    ${legacyId ? "'" + legacyId + "'" : "NULL"},${expires})`;
execFileSync("cf", ["d1", "query", "4f4c6bc4-2b23-4cc1-8874-56c926170c02", "--sql", sql, "--quiet"],
  { stdio: "pipe" });
const dir = join(homedir(), ".config", "axiara", "invites");
mkdirSync(dir, { recursive: true, mode: 0o700 });
const file = join(dir, `invite-${hash.slice(0, 12)}.txt`);
writeFileSync(file, `Email: ${email}\nInvitation: ${code}\nExpires: ${new Date(expires).toISOString()}\n`, { mode: 0o600, flag: "wx" });
console.log(file);
