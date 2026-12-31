// Private Backblaze B2 object storage. Call only after workspace authorization.
import { AwsClient } from "aws4fetch";

export interface B2Env {
  B2_BUCKET?: string;
  B2_ENDPOINT?: string;
  B2_KEY_ID?: string;
  B2_APPLICATION_KEY?: string;
  B2_ENABLED?: string;
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const SHA256 = /^[0-9a-f]{64}$/;
export const MAX_ARTIFACT_BYTES = 8 * 1024 * 1024;

export function objectKey(tenant: string, hash: string): string {
  if (!UUID.test(tenant) || !SHA256.test(hash)) throw new Error("INVALID_OBJECT_KEY");
  return `tenants/${tenant.toLowerCase()}/sha256/${hash}`;
}

export async function sha256(bytes: Uint8Array<ArrayBuffer>): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, "0")).join("");
}

export function b2Configured(env: B2Env): boolean {
  return Boolean(env.B2_BUCKET?.trim() && env.B2_ENDPOINT?.trim()
    && env.B2_KEY_ID?.trim() && env.B2_APPLICATION_KEY?.trim());
}

export function createB2Store(env: B2Env, fetcher: typeof fetch = fetch) {
  const endpoint = env.B2_ENDPOINT?.trim().replace(/\/$/, "") ?? "";
  const match = /^https:\/\/s3\.([a-z0-9-]+)\.backblazeb2\.com$/.exec(endpoint);
  const bucket = env.B2_BUCKET?.trim() ?? "";
  if (!b2Configured(env) || !match || !/^[a-zA-Z0-9-]{6,63}$/.test(bucket))
    throw new Error("B2_NOT_CONFIGURED");
  const signer = new AwsClient({
    accessKeyId: env.B2_KEY_ID!.trim(), secretAccessKey: env.B2_APPLICATION_KEY!.trim(),
    service: "s3", region: match[1], retries: 0,
  });

  async function request(method: "GET" | "PUT" | "DELETE", tenant: string, hash: string,
                         bytes?: Uint8Array<ArrayBuffer>): Promise<Response> {
    const url = `${endpoint}/${bucket}/${objectKey(tenant, hash)}`;
    const signed = await signer.sign(url, {
      method, ...(bytes ? { body: bytes } : {}), redirect: "error",
      signal: AbortSignal.timeout(20000),
    });
    return fetcher(signed);
  }

  async function getArtifact(tenant: string, hash: string): Promise<Uint8Array<ArrayBuffer> | null> {
    const response = await request("GET", tenant, hash);
    if (response.status === 404) return null;
    if (!response.ok || !response.body) throw new Error("B2_READ_FAILED");
    const length = Number(response.headers.get("content-length") ?? 0);
    if (length > MAX_ARTIFACT_BYTES) { await response.body.cancel(); throw new Error("ARTIFACT_TOO_LARGE"); }
    const reader = response.body.getReader();
    const chunks: Uint8Array[] = [];
    let size = 0;
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > MAX_ARTIFACT_BYTES) { await reader.cancel(); throw new Error("ARTIFACT_TOO_LARGE"); }
      chunks.push(value);
    }
    const bytes = new Uint8Array(size);
    let offset = 0;
    for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.byteLength; }
    if (await sha256(bytes) !== hash) throw new Error("ARTIFACT_INTEGRITY_FAILED");
    return bytes;
  }

  return {
    getArtifact,
    async putArtifact(tenant: string, bytes: Uint8Array<ArrayBuffer>): Promise<string> {
      if (bytes.byteLength > MAX_ARTIFACT_BYTES) throw new Error("ARTIFACT_TOO_LARGE");
      const hash = await sha256(bytes);
      const response = await request("PUT", tenant, hash, bytes);
      if (!response.ok) throw new Error("B2_WRITE_FAILED");
      return hash;
    },
    // Deleting by name may retain older B2 versions. Only used for disposable probes.
    async deleteProbe(tenant: string, hash: string): Promise<void> {
      const response = await request("DELETE", tenant, hash);
      if (!response.ok && response.status !== 404) throw new Error("B2_DELETE_FAILED");
    },
  };
}
