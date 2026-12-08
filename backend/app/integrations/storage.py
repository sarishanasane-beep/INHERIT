"""Object storage abstraction keeping raw filesystem paths isolated from APIs."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from backend.app.core.config import Settings, get_settings
from backend.app.core.errors import AppError, NotFoundError


class ObjectStorage(ABC):
    """Abstract storage backend for immutable uploaded document bytes."""

    @abstractmethod
    def put_bytes(self, organization_id: str, storage_key: str, data: bytes) -> None:
        """Persist document bytes scoped by organization_id and randomized storage_key."""

    @abstractmethod
    def get_bytes(self, organization_id: str, storage_key: str) -> bytes:
        """Retrieve document bytes for an authorized organization."""

    @abstractmethod
    def delete_bytes(self, organization_id: str, storage_key: str) -> None:
        """Delete stored bytes cleanly during upload error rollback."""


class LocalObjectStorage(ObjectStorage):
    """Development-only local filesystem storage isolated under a configured root."""

    def __init__(self, root_dir: str | Path) -> None:
        self._root = Path(root_dir).resolve()
        self._root.mkdir(parents=True, exist_ok=True)

    def _safe_path(self, organization_id: str, storage_key: str) -> Path:
        if "/" in organization_id or "\\" in organization_id or ".." in organization_id:
            raise AppError("invalid_storage_key", "Invalid organization storage scope.", 400)
        if "/" in storage_key or "\\" in storage_key or ".." in storage_key:
            raise AppError("invalid_storage_key", "Invalid object storage key.", 400)
        target = (self._root / organization_id / storage_key).resolve()
        if not target.is_relative_to(self._root):
            raise AppError("invalid_storage_key", "Path traversal rejected.", 400)
        return target

    def put_bytes(self, organization_id: str, storage_key: str, data: bytes) -> None:
        path = self._safe_path(organization_id, storage_key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def get_bytes(self, organization_id: str, storage_key: str) -> bytes:
        path = self._safe_path(organization_id, storage_key)
        if not path.is_file():
            raise NotFoundError("Stored document content not found.")
        return path.read_bytes()

    def delete_bytes(self, organization_id: str, storage_key: str) -> None:
        path = self._safe_path(organization_id, storage_key)
        if path.is_file():
            path.unlink()


class S3ObjectStorageStub(ObjectStorage):
    """Placeholder boundary for production S3-compatible object storage."""

    def put_bytes(self, organization_id: str, storage_key: str, data: bytes) -> None:
        raise NotImplementedError(
            "Configure S3 credentials and boto3 adapter before using s3_stub storage."
        )

    def get_bytes(self, organization_id: str, storage_key: str) -> bytes:
        raise NotImplementedError(
            "Configure S3 credentials and boto3 adapter before using s3_stub storage."
        )

    def delete_bytes(self, organization_id: str, storage_key: str) -> None:
        raise NotImplementedError(
            "Configure S3 credentials and boto3 adapter before using s3_stub storage."
        )


def build_object_storage(settings: Settings | None = None) -> ObjectStorage:
    """Return configured ObjectStorage implementation (fail closed in staging/production)."""
    cfg = settings or get_settings()
    if cfg.inherit_env in {"staging", "production"} and cfg.storage_backend == "local":
        raise RuntimeError(
            "Local filesystem storage is forbidden in staging and production environments."
        )
    if cfg.storage_backend == "s3_stub":
        return S3ObjectStorageStub()
    return LocalObjectStorage(cfg.local_storage_root)
