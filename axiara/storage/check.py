"""Run a small storage round-trip: python -m axiara.storage.check."""

from uuid import uuid4

from axiara.config import get_settings
from axiara.core.errors import AxiaraError
from axiara.storage.factory import create_object_store


def main() -> int:
    settings = get_settings()
    store = create_object_store(settings)
    try:
        obj = store.put_bytes(
            tenant_id=str(uuid4()), category="storage-check", data=b"Axiara storage check", suffix=".txt"
        )
        try:
            if store.get_bytes(obj.object_ref, expected_sha256=obj.sha256) != b"Axiara storage check":
                print("Storage round-trip failed: content mismatch")
                return 1
        finally:
            store.delete_object(obj.object_ref)
    except AxiaraError as exc:
        print(f"Storage check failed: {exc.reason_code}")
        return 1
    print(f"Storage round-trip OK ({settings.object_store_backend})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
