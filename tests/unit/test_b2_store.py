from io import BytesIO

import pytest
from botocore.exceptions import ClientError
from botocore.response import StreamingBody
from pydantic import ValidationError as SettingsError

from axiara.config import Settings
from axiara.core.errors import AxiaraError, ValidationError
from axiara.storage.b2_store import B2ObjectStore
from axiara.storage.factory import create_object_store
from axiara.storage.object_store import LocalObjectStore


class FakeS3:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.error: str | None = None

    def get_object(self, **kwargs) -> dict:
        key = kwargs["Key"]
        if self.error or key not in self.objects:
            raise ClientError({"Error": {"Code": self.error or "NoSuchKey"}}, "GetObject")
        data = self.objects[key]
        return {"Body": StreamingBody(BytesIO(data), len(data))}

    def put_object(self, **kwargs) -> None:
        self.objects[kwargs["Key"]] = kwargs["Body"]

    def head_object(self, **kwargs) -> None:
        if kwargs["Key"] not in self.objects:
            raise ClientError({"Error": {"Code": "404"}}, "HeadObject")

    def delete_object(self, **kwargs) -> None:
        del self.objects[kwargs["Key"]]


def test_b2_roundtrip_integrity_and_tenant_scope() -> None:
    client = FakeS3()
    store = B2ObjectStore(client, "test-bucket")
    obj = store.put_bytes(tenant_id="tenant-1", category="snapshots", data=b"hello")
    store.assert_tenant_ref(obj.object_ref, "tenant-1")
    with pytest.raises(ValidationError):
        store.assert_tenant_ref(obj.object_ref, "tenant-2")
    with pytest.raises(ValidationError):
        store.get_bytes("../secret")
    assert store.get_bytes(obj.object_ref, expected_sha256=obj.sha256) == b"hello"
    assert store.put_bytes(tenant_id="tenant-1", category="snapshots", data=b"hello") == obj
    client.objects[obj.object_ref] = b"tampered"
    with pytest.raises(ValidationError):
        store.put_bytes(tenant_id="tenant-1", category="snapshots", data=b"hello")
    assert store.delete_object(obj.object_ref)
    assert not store.delete_object(obj.object_ref)


def test_b2_access_error_does_not_fall_back_to_write() -> None:
    client = FakeS3()
    client.error = "AccessDenied"
    with pytest.raises(AxiaraError, match="Object storage request failed"):
        B2ObjectStore(client, "test-bucket").put_bytes(
            tenant_id="tenant-1", category="snapshots", data=b"hello"
        )
    assert not client.objects


def test_storage_configuration(tmp_path) -> None:
    settings = Settings(_env_file=None, object_store_backend="local", object_store_dir=tmp_path)
    assert isinstance(create_object_store(settings), LocalObjectStore)
    with pytest.raises(SettingsError):
        Settings(_env_file=None, object_store_backend="b2", b2_endpoint_url="https://example.com")
    with pytest.raises(SettingsError):
        Settings(_env_file=None, object_store_backend="b2",
                 b2_endpoint_url="https://s3.us-west-004.backblazeb2.com")
    configured = Settings(
        _env_file=None, object_store_backend="b2", b2_bucket="test-bucket",
        b2_endpoint_url="https://s3.us-west-004.backblazeb2.com",
        b2_key_id="test-id", b2_application_key="test-key",
    )
    assert isinstance(create_object_store(configured), B2ObjectStore)
