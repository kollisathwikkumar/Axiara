"""Backblaze B2 storage through its S3-compatible API."""

from __future__ import annotations

from typing import Any

from botocore.exceptions import BotoCoreError, ClientError

from axiara.core.canonical import sha256_bytes
from axiara.core.errors import AxiaraError, NotFoundError, ValidationError
from axiara.storage.object_store import (
    StoredObject,
    assert_tenant_ref,
    make_object_ref,
    validate_object_ref,
)


def _missing(exc: ClientError) -> bool:
    return str(exc.response.get("Error", {}).get("Code", "")) in {"NoSuchKey", "NotFound", "404"}


def _unavailable() -> AxiaraError:
    return AxiaraError("OBJECT_STORAGE_UNAVAILABLE", "Object storage request failed", status_code=503)


MAX_READ_BYTES = 64 * 1024 * 1024  # 64 MiB safety cap


class B2ObjectStore:
    def __init__(self, client: Any, bucket: str, max_read_bytes: int = MAX_READ_BYTES) -> None:
        self.client = client
        self.bucket = bucket
        self.max_read_bytes = max(1, int(max_read_bytes))

    def put_bytes(
        self, *, tenant_id: str, category: str, data: bytes, suffix: str = ".bin"
    ) -> StoredObject:
        digest = sha256_bytes(data)
        ref = make_object_ref(tenant_id=tenant_id, category=category, digest=digest, suffix=suffix)
        # Verify existing bytes rather than trusting provider metadata or ETags.
        try:
            self.get_bytes(ref, expected_sha256=digest)
        except NotFoundError:
            try:
                self.client.put_object(Bucket=self.bucket, Key=ref, Body=data)
            except (ClientError, BotoCoreError) as exc:
                raise _unavailable() from exc
        return StoredObject(object_ref=ref, sha256=digest, byte_size=len(data))

    def get_bytes(self, object_ref: str, *, expected_sha256: str | None = None) -> bytes:
        validate_object_ref(object_ref)
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=object_ref)
            body = response["Body"]
            try:
                content_length = response.get("ContentLength")
                if isinstance(content_length, int) and content_length > self.max_read_bytes:
                    raise ValidationError("ARTIFACT_TOO_LARGE", "Stored artifact exceeds maximum allowed size")
                chunks: list[bytes] = []
                total = 0
                while True:
                    chunk = body.read(65_536)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > self.max_read_bytes:
                        raise ValidationError("ARTIFACT_TOO_LARGE", "Stored artifact exceeds maximum allowed size")
                    chunks.append(chunk)
                data = b"".join(chunks)
            finally:
                body.close()
        except ValidationError:
            raise
        except ClientError as exc:
            if _missing(exc):
                raise NotFoundError("ARTIFACT_NOT_FOUND", "Stored artifact not found") from exc
            raise _unavailable() from exc
        except (BotoCoreError, OSError) as exc:
            raise _unavailable() from exc
        if expected_sha256 is not None and sha256_bytes(data) != expected_sha256:
            raise ValidationError("ARTIFACT_INTEGRITY_FAILED", "Stored artifact hash mismatch detected")
        return data

    def assert_tenant_ref(self, object_ref: str, tenant_id: str) -> None:
        assert_tenant_ref(object_ref, tenant_id)

    def delete_object(self, object_ref: str) -> bool:
        validate_object_ref(object_ref)
        try:
            self.client.head_object(Bucket=self.bucket, Key=object_ref)
            self.client.delete_object(Bucket=self.bucket, Key=object_ref)
        except ClientError as exc:
            if _missing(exc):
                return False
            raise _unavailable() from exc
        except BotoCoreError as exc:
            raise _unavailable() from exc
        return True
