import test from "node:test";
import assert from "node:assert/strict";
import { createB2Store, objectKey } from "../src/objects.ts";
import { checkB2 } from "../src/storage-check.ts";

const tenant = "12345678-1234-1234-1234-123456789abc";
const env = {
  B2_BUCKET: "axiara-storage-test",
  B2_ENDPOINT: "https://s3.us-west-004.backblazeb2.com",
  B2_KEY_ID: "test-key-id",
  B2_APPLICATION_KEY: "test-application-key",
};

function fakeB2() {
  const objects = new Map();
  const fetcher = async request => {
    assert.match(request.headers.get("Authorization"), /^AWS4-HMAC-SHA256 /);
    assert.equal(new URL(request.url).origin, env.B2_ENDPOINT);
    if (request.method === "PUT") {
      objects.set(request.url, new Uint8Array(await request.arrayBuffer()));
      return new Response(null, { status: 200 });
    }
    if (request.method === "DELETE") {
      objects.delete(request.url);
      return new Response(null, { status: 204 });
    }
    return objects.has(request.url) ? new Response(objects.get(request.url)) : new Response(null, { status: 404 });
  };
  return { objects, fetcher };
}

test("B2 signs requests, scopes keys and detects corrupted objects", async () => {
  const { objects, fetcher } = fakeB2();
  const store = createB2Store(env, fetcher);
  const bytes = new TextEncoder().encode("hello");
  const hash = await store.putArtifact(tenant, bytes);
  assert.match(objectKey(tenant, hash), /^tenants\/12345678-1234-1234-1234-123456789abc\/sha256\//);
  assert.deepEqual(await store.getArtifact(tenant, hash), bytes);
  assert.equal(await store.getArtifact("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", hash), null);
  objects.set([...objects.keys()][0], new TextEncoder().encode("tampered"));
  await assert.rejects(store.getArtifact(tenant, hash), /ARTIFACT_INTEGRITY_FAILED/);
  await assert.rejects(store.getArtifact("../other", hash), /INVALID_OBJECT_KEY/);
});

test("B2 probe checks write, read, hash and deletion without exposing credentials", async () => {
  const { objects, fetcher } = fakeB2();
  const result = await checkB2(env, tenant, fetcher);
  assert.equal(result.status, 200);
  assert.deepEqual((await result.json()).checks, ["write", "read", "sha256", "delete"]);
  assert.equal(objects.size, 0);
  assert.equal((await checkB2({}, tenant, fetcher)).status, 503);
  assert.equal((await checkB2(env, tenant, async () => new Response(null, { status: 403 }))).status, 502);
  assert.throws(() => createB2Store({ ...env, B2_ENDPOINT: "https://example.com" }), /B2_NOT_CONFIGURED/);
});
