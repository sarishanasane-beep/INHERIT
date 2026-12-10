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


import re as _re
from pathlib import Path as _Path
from typing import Any as _Any, Protocol as _Protocol
from urllib.parse import unquote as _unquote

from backend.app.core.errors import AppError as _AppError
from backend.app.core.metrics import metrics_registry as _metrics_registry

_SAFE_KEY_SEGMENT_RE = _re.compile(r"^[A-Za-z0-9._-]+$")


class S3Client(_Protocol):
    """Minimal S3-compatible client interface (satisfied by boto3 S3 client)."""

    def put_object(self, **kwargs: _Any) -> _Any: ...
    def get_object(self, **kwargs: _Any) -> _Any: ...
    def delete_object(self, **kwargs: _Any) -> _Any: ...
    def generate_presigned_url(
        self,
        ClientMethod: str,
        Params: dict[str, _Any],
        ExpiresIn: int,
    ) -> str: ...


class S3ObjectStorage(ObjectStorage):
    """Private S3-compatible object storage adapter with SSE and tenant-prefix isolation."""

    def __init__(
        self,
        *,
        bucket: str,
        region: str = "us-east-1",
        endpoint_url: str | None = None,
        access_key_id: str | None = None,
        secret_access_key: str | None = None,
        kms_key_id: str | None = None,
        use_ssl: bool = True,
        signed_url_expiry_seconds: int = 120,
        client: S3Client | None = None,
    ) -> None:
        clean_bucket = bucket.strip()
        if not clean_bucket:
            raise ValueError("S3ObjectStorage requires a non-empty bucket name.")
        if signed_url_expiry_seconds < 1 or signed_url_expiry_seconds > 300:
            raise ValueError("Signed URL expiry must be between 1 and 300 seconds.")

        self._bucket = clean_bucket
        self._region = region.strip() or "us-east-1"
        self._endpoint_url = (endpoint_url or "").strip() or None
        self._kms_key_id = (kms_key_id or "").strip() or None
        self._use_ssl = use_ssl
        self._default_expiry = signed_url_expiry_seconds

        if client is not None:
            self._client: S3Client = client
        else:
            try:
                import boto3  # type: ignore[import-not-found]
                from botocore.config import Config  # type: ignore[import-not-found]
            except ImportError as exc:
                raise RuntimeError(
                    "boto3 is required when STORAGE_BACKEND=s3 (install with `pip install .[s3]`)."
                ) from exc
            client_kwargs: dict[str, _Any] = {
                "region_name": self._region,
                "endpoint_url": self._endpoint_url,
                "use_ssl": self._use_ssl,
                "config": Config(signature_version="s3v4"),
            }
            if (access_key_id or "").strip() and (secret_access_key or "").strip():
                client_kwargs["aws_access_key_id"] = access_key_id.strip()
                client_kwargs["aws_secret_access_key"] = secret_access_key.strip()
            self._client = boto3.client("s3", **client_kwargs)

    @staticmethod
    def _object_key(organization_id: str, storage_key: str) -> str:
        org = organization_id.strip()
        raw_key = storage_key.strip()
        decoded_org = _unquote(org)
        decoded_key = _unquote(raw_key)
        if decoded_org != org or decoded_key != raw_key:
            raise ValueError("Encoded path characters are not permitted in S3 object keys.")
        key = _Path(raw_key).name
        if not org or not _SAFE_KEY_SEGMENT_RE.fullmatch(org) or org in {".", ".."}:
            raise ValueError("Invalid organization_id for S3 object key.")
        if (
            not raw_key
            or key != raw_key
            or not _SAFE_KEY_SEGMENT_RE.fullmatch(key)
            or key in {".", ".."}
        ):
            raise ValueError("Invalid storage_key for S3 object key.")
        return f"{org}/{key}"

    def _encryption_params(self) -> dict[str, str]:
        if self._kms_key_id:
            return {
                "ServerSideEncryption": "aws:kms",
                "SSEKMSKeyId": self._kms_key_id,
            }
        return {"ServerSideEncryption": "AES256"}

    def put_bytes(self, organization_id: str, storage_key: str, data: bytes) -> None:
        object_key = self._object_key(organization_id, storage_key)
        try:
            self._client.put_object(
                Bucket=self._bucket,
                Key=object_key,
                Body=data,
                **self._encryption_params(),
            )
        except Exception as exc:
            _metrics_registry.increment("storage_errors_total")
            raise _AppError("storage_error", "Object storage write failed.", status_code=502) from exc

    def get_bytes(self, organization_id: str, storage_key: str) -> bytes:
        object_key = self._object_key(organization_id, storage_key)
        try:
            response = self._client.get_object(Bucket=self._bucket, Key=object_key)
            body = response["Body"]
            raw = body.read()
            if isinstance(raw, bytearray):
                return bytes(raw)
            if not isinstance(raw, bytes):
                raise TypeError("Unexpected object stream type.")
            return raw
        except _AppError:
            raise
        except Exception as exc:
            _metrics_registry.increment("storage_errors_total")
            raise _AppError("storage_error", "Object storage read failed.", status_code=502) from exc

    def delete_bytes(self, organization_id: str, storage_key: str) -> None:
        object_key = self._object_key(organization_id, storage_key)
        try:
            self._client.delete_object(Bucket=self._bucket, Key=object_key)
        except Exception as exc:
            _metrics_registry.increment("storage_errors_total")
            raise _AppError("storage_error", "Object storage delete failed.", status_code=502) from exc

    def generate_presigned_download_url(
        self,
        organization_id: str,
        storage_key: str,
        *,
        filename: str | None = None,
        expires_in: int | None = None,
    ) -> str:
        expiry = expires_in if expires_in is not None else self._default_expiry
        if expiry < 1 or expiry > 300:
            raise ValueError("Presigned download expiry must be between 1 and 300 seconds.")
        object_key = self._object_key(organization_id, storage_key)
        params: dict[str, _Any] = {
            "Bucket": self._bucket,
            "Key": object_key,
        }
        if filename:
            safe_name = _re.sub(r"[^A-Za-z0-9._-]", "_", _Path(filename).name)[:120] or "document"
            params["ResponseContentDisposition"] = f'attachment; filename="{safe_name}"'
        try:
            return self._client.generate_presigned_url(
                ClientMethod="get_object",
                Params=params,
                ExpiresIn=expiry,
            )
        except Exception as exc:
            _metrics_registry.increment("storage_errors_total")
            raise _AppError("storage_error", "Failed to sign download URL.", status_code=502) from exc

    def generate_presigned_upload_url(
        self,
        organization_id: str,
        storage_key: str,
        *,
        content_type: str = "application/octet-stream",
        expires_in: int | None = None,
    ) -> str:
        expiry = expires_in if expires_in is not None else self._default_expiry
        if expiry < 1 or expiry > 300:
            raise ValueError("Presigned upload expiry must be between 1 and 300 seconds.")
        object_key = self._object_key(organization_id, storage_key)
        params: dict[str, _Any] = {
            "Bucket": self._bucket,
            "Key": object_key,
            "ContentType": content_type,
            **self._encryption_params(),
        }
        try:
            return self._client.generate_presigned_url(
                ClientMethod="put_object",
                Params=params,
                ExpiresIn=expiry,
            )
        except Exception as exc:
            _metrics_registry.increment("storage_errors_total")
            raise _AppError("storage_error", "Failed to sign upload URL.", status_code=502) from exc


def _build_s3_storage(cfg: Settings) -> S3ObjectStorage:
    if not cfg.s3_bucket.strip():
        raise RuntimeError("STORAGE_BACKEND=s3 requires S3_BUCKET to be configured.")
    return S3ObjectStorage(
        bucket=cfg.s3_bucket,
        region=cfg.s3_region,
        endpoint_url=cfg.s3_endpoint_url or None,
        access_key_id=cfg.s3_access_key_id or None,
        secret_access_key=cfg.s3_secret_access_key or None,
        kms_key_id=cfg.s3_kms_key_id or None,
        use_ssl=cfg.s3_use_ssl,
        signed_url_expiry_seconds=cfg.s3_signed_url_expiry_seconds,
    )


def build_object_storage(settings: Settings | None = None) -> ObjectStorage:
    """Return configured ObjectStorage implementation (fail closed in staging/production)."""
    cfg = settings or get_settings()
    if cfg.storage_backend == "s3":
        return _build_s3_storage(cfg)
    if cfg.inherit_env in {"staging", "production"} and cfg.storage_backend == "local":
        raise RuntimeError(
            "Local filesystem storage is forbidden in staging and production environments."
        )
    if cfg.storage_backend == "s3_stub":
        return S3ObjectStorageStub()
    return LocalObjectStorage(cfg.local_storage_root)
