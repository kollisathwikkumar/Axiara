"""Private versioned content-addressed object storage."""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from axiara.core.canonical import sha256_bytes
from axiara.core.errors import NotFoundError, ValidationError


@dataclass(frozen=True)
class StoredObject:
    object_ref: str
    sha256: str
    byte_size: int


class ObjectStore(Protocol):
    def put_bytes(self, *, tenant_id: str, category: str, data: bytes, suffix: str = ".bin") -> StoredObject: ...
    def get_bytes(self, object_ref: str, *, expected_sha256: str | None = None) -> bytes: ...
    def assert_tenant_ref(self, object_ref: str, tenant_id: str) -> None: ...
    def delete_object(self, object_ref: str) -> bool: ...


def make_object_ref(*, tenant_id: str, category: str, digest: str, suffix: str) -> str:
    safe_category = "".join(ch for ch in category if ch.isalnum() or ch in ("_", "-"))
    if not safe_category:
        raise ValidationError("INVALID_CATEGORY", "Invalid artifact category")
    safe_tenant = "".join(ch for ch in tenant_id if ch.isalnum() or ch == "-")
    if not safe_tenant:
        raise ValidationError("INVALID_TENANT", "Invalid tenant key")
    if not suffix.startswith(".") or not all(ch.isalnum() or ch == "." for ch in suffix):
        raise ValidationError("INVALID_SUFFIX", "Invalid artifact suffix")
    return f"tenants/{safe_tenant}/{safe_category}/{digest[:2]}/{digest}{suffix}"


def validate_object_ref(object_ref: str) -> None:
    if (
        not object_ref
        or "\x00" in object_ref
        or "\\" in object_ref
        or object_ref.startswith("/")
        or ".." in Path(object_ref).parts
    ):
        raise ValidationError("INVALID_OBJECT_REF", "Invalid object storage reference")


def assert_tenant_ref(object_ref: str, tenant_id: str) -> None:
    validate_object_ref(object_ref)
    safe_tenant = "".join(ch for ch in tenant_id if ch.isalnum() or ch == "-")
    if not safe_tenant or not object_ref.startswith(f"tenants/{safe_tenant}/"):
        raise ValidationError("TENANT_STORAGE_MISMATCH", "Object does not belong to tenant")


class LocalObjectStore:
    """Private tenant-partitioned content-addressed object store with path-traversal protection."""

    def __init__(self, root_dir: Path) -> None:
        self.root_dir = root_dir.resolve()
        self.root_dir.mkdir(parents=True, exist_ok=True, mode=0o700)

    def _safe_resolve(self, object_ref: str) -> Path:
        validate_object_ref(object_ref)
        resolved = (self.root_dir / object_ref).resolve()
        if not resolved.is_relative_to(self.root_dir):
            raise ValidationError("INVALID_OBJECT_REF", "Object path escapes storage root")
        return resolved

    def put_bytes(
        self,
        *,
        tenant_id: str,
        category: str,
        data: bytes,
        suffix: str = ".bin",
    ) -> StoredObject:
        digest = sha256_bytes(data)
        object_ref = make_object_ref(tenant_id=tenant_id, category=category, digest=digest, suffix=suffix)
        path = self._safe_resolve(object_ref)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if path.exists():
            # Verify existing content-addressed file has not been tampered with
            if sha256_bytes(path.read_bytes()) != digest:
                raise ValidationError("ARTIFACT_INTEGRITY_FAILED", "Existing content-addressed object hash mismatch")
            return StoredObject(object_ref=object_ref, sha256=digest, byte_size=len(data))

        tmp_path: Path | None = None
        try:
            fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=".tmp.", suffix=suffix)
            tmp_path = Path(tmp_name)
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            os.chmod(tmp_path, 0o600)
            os.replace(tmp_path, path)
            tmp_path = None
        finally:
            if tmp_path is not None and tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
        return StoredObject(object_ref=object_ref, sha256=digest, byte_size=len(data))

    def get_bytes(self, object_ref: str, *, expected_sha256: str | None = None) -> bytes:
        path = self._safe_resolve(object_ref)
        if not path.is_file():
            raise NotFoundError("ARTIFACT_NOT_FOUND", "Stored artifact not found")
        data = path.read_bytes()
        if expected_sha256 is not None:
            actual = sha256_bytes(data)
            if actual != expected_sha256:
                raise ValidationError(
                    "ARTIFACT_INTEGRITY_FAILED",
                    "Stored artifact hash mismatch detected",
                )
        return data

    def assert_tenant_ref(self, object_ref: str, tenant_id: str) -> None:
        assert_tenant_ref(object_ref, tenant_id)

    def delete_object(self, object_ref: str) -> bool:
        path = self._safe_resolve(object_ref)
        if path.is_file():
            path.unlink()
            return True
        return False
