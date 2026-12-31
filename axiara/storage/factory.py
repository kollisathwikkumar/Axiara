"""Construct the configured storage backend for API and worker processes."""

from __future__ import annotations

import boto3
from botocore.config import Config

from axiara.config import Settings
from axiara.storage.b2_store import B2ObjectStore
from axiara.storage.object_store import LocalObjectStore, ObjectStore


def create_object_store(settings: Settings) -> ObjectStore:
    if settings.object_store_backend == "local":
        return LocalObjectStore(settings.object_store_dir)
    region = settings.b2_endpoint_url.split(".")[1]
    client = boto3.client(
        "s3",
        endpoint_url=settings.b2_endpoint_url,
        region_name=region,
        aws_access_key_id=settings.b2_key_id.get_secret_value(),
        aws_secret_access_key=settings.b2_application_key.get_secret_value(),
        config=Config(signature_version="s3v4", connect_timeout=5, read_timeout=30,
                      retries={"max_attempts": 3, "mode": "standard"}),
    )
    return B2ObjectStore(client, settings.b2_bucket)
