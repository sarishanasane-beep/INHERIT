"""Upload validation, checksum calculation, and malware scanning boundary."""

from __future__ import annotations

import hashlib
import json
import uuid
from pathlib import Path
from typing import Protocol

from backend.app.core.errors import ValidationDomainError

ALLOWED_EXTENSIONS = {
    ".txt",
    ".md",
    ".json",
    ".csv",
    ".yaml",
    ".yml",
    ".pdf",
    ".py",
    ".ts",
    ".tsx",
}

ALLOWED_MIME_PREFIXES = (
    "text/",
    "application/json",
    "application/pdf",
    "application/csv",
    "application/x-yaml",
    "application/yaml",
)

TEXT_EXTRACTABLE_EXTENSIONS = {".txt", ".md", ".json", ".csv", ".yaml", ".yml", ".py", ".ts", ".tsx"}


class MalwareScanner(Protocol):
    """Integration boundary for pre-storage malware scanning."""

    def scan_bytes(self, content: bytes, extension: str) -> None:
        """Raise ValidationDomainError if content is unsafe."""


class DevNoOpMalwareScanner:
    """Development placeholder scanner that checks basic binary null-byte anomalies."""

    def scan_bytes(self, content: bytes, extension: str) -> None:
        if extension in TEXT_EXTRACTABLE_EXTENSIONS and b"\x00" in content:
            raise ValidationDomainError("Text upload contains unexpected null bytes.")


def validate_upload(
    filename: str,
    content_type: str | None,
    data: bytes,
    max_bytes: int,
    scanner: MalwareScanner | None = None,
) -> tuple[str, str, str, str]:
    """Validate uploaded file and return (safe_storage_key, normalized_ext, mime, sha256)."""
    if not filename or not filename.strip():
        raise ValidationDomainError("Uploaded filename cannot be empty.")
    if len(data) == 0:
        raise ValidationDomainError("Uploaded file cannot be empty.")
    if len(data) > max_bytes:
        raise ValidationDomainError(
            f"Uploaded file exceeds maximum allowed size of {max_bytes} bytes."
        )

    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValidationDomainError(
            f"Unsupported file extension '{ext or '<none>'}'. Allowed: {sorted(ALLOWED_EXTENSIONS)}."
        )

    mime = (content_type or "application/octet-stream").split(";")[0].strip().lower()
    if mime != "application/octet-stream" and not any(
        mime.startswith(prefix) for prefix in ALLOWED_MIME_PREFIXES
    ):
        raise ValidationDomainError(f"Unsupported MIME type '{mime}'.")

    # Signature / structural verification beyond filename extension and MIME header
    if ext == ".pdf" and not data.lstrip().startswith(b"%PDF-"):
        raise ValidationDomainError("File does not carry a valid PDF signature.")
    if ext == ".json":
        try:
            json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValidationDomainError("Uploaded .json file is not valid UTF-8 JSON.") from exc

    active_scanner = scanner or DevNoOpMalwareScanner()
    active_scanner.scan_bytes(data, ext)

    checksum = hashlib.sha256(data).hexdigest()
    storage_key = f"{uuid.uuid4()}{ext}"
    return storage_key, ext, mime, checksum
