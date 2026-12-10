"""Upload validation, checksum calculation, and malware scanning boundary."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import socket
import struct
import threading
import time
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from backend.app.core.config import Settings, get_settings
from backend.app.core.errors import AppError, ValidationDomainError

ALLOWED_EXTENSIONS = {
    ".txt",
    ".md",
    ".json",
    ".csv",
    ".yaml",
    ".yml",
    ".pdf",
    ".docx",
    ".py",
    ".ts",
    ".tsx",
}

ALLOWED_MIME_PREFIXES = (
    "text/",
    "application/json",
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/csv",
    "application/x-yaml",
    "application/yaml",
)

MAX_DOCX_ZIP_ENTRIES = 512
MAX_DOCX_UNCOMPRESSED_BYTES = 30 * 1024 * 1024
MAX_DOCX_COMPRESSION_RATIO = 50.0

TEXT_EXTRACTABLE_EXTENSIONS = {".txt", ".md", ".json", ".csv", ".yaml", ".yml", ".py", ".ts", ".tsx"}
VALID_SCAN_STATUSES = {"pending_scan", "scanning", "clean", "infected", "scan_failed"}


@dataclass(frozen=True)
class ScanResult:
    """Structured malware scan outcome attached to a document version."""

    status: Literal["clean", "infected", "scan_failed"]
    engine: str
    signature: str | None = None
    detail: str = ""


class MalwareScannerUnavailableError(AppError):
    """Raised when the configured malware scanner cannot be reached (fail closed)."""

    def __init__(self, message: str = "Malware scanner unavailable.") -> None:
        super().__init__("malware_scanner_unavailable", message, status_code=503)


class MalwareScanner(Protocol):
    """Integration boundary for pre-storage and async malware scanning."""

    def scan_bytes(self, content: bytes, extension: str) -> None:
        """Raise ValidationDomainError or MalwareScannerUnavailableError if unsafe/unavailable."""

    def scan_payload(self, content: bytes, extension: str) -> ScanResult:
        """Return a structured ScanResult without returning raw payload bytes."""


class DevNoOpMalwareScanner:
    """Development/test-only placeholder scanner strictly disabled in staging/production."""

    def scan_payload(self, content: bytes, extension: str) -> ScanResult:
        if extension in TEXT_EXTRACTABLE_EXTENSIONS and b"\x00" in content:
            return ScanResult(
                status="infected",
                engine="dev_noop",
                signature="unexpected_null_bytes_in_text",
                detail="Text upload contains unexpected null bytes.",
            )
        return ScanResult(status="clean", engine="dev_noop")

    def scan_bytes(self, content: bytes, extension: str) -> None:
        res = self.scan_payload(content, extension)
        if res.status == "infected":
            raise ValidationDomainError(res.detail or "Text upload contains unexpected null bytes.")


_SHARED_SEMAPHORE_LOCK = threading.Lock()
_SHARED_SEMAPHORES: dict[tuple[str, int, int], threading.BoundedSemaphore] = {}


def get_shared_scan_semaphore(
    host: str, port: int, max_concurrent_scans: int
) -> threading.BoundedSemaphore:
    """Return a process-wide semaphore shared across all requests targeting the same clamd endpoint."""
    key = (host.strip().lower(), port, max_concurrent_scans)
    with _SHARED_SEMAPHORE_LOCK:
        sem = _SHARED_SEMAPHORES.get(key)
        if sem is None:
            sem = threading.BoundedSemaphore(max_concurrent_scans)
            _SHARED_SEMAPHORES[key] = sem
        return sem


class ClamAVMalwareScanner:
    """TCP clamd INSTREAM scanner with bounded concurrency, failing closed on detections/outages."""

    def __init__(
        self,
        *,
        host: str,
        port: int = 3310,
        timeout_seconds: float = 10.0,
        chunk_size: int = 65536,
        max_scan_bytes: int = 25 * 1024 * 1024,
        max_concurrent_scans: int = 2,
        queue_wait_seconds: float = 2.0,
        semaphore: threading.BoundedSemaphore | None = None,
    ) -> None:
        clean_host = host.strip()
        if not clean_host:
            raise ValueError("ClamAVMalwareScanner requires a non-empty host.")
        if port < 1 or port > 65535:
            raise ValueError("ClamAV port must be between 1 and 65535.")
        if max_scan_bytes < 1:
            raise ValueError("ClamAV max_scan_bytes must be positive.")
        if max_concurrent_scans < 1:
            raise ValueError("ClamAV max_concurrent_scans must be positive.")
        if queue_wait_seconds <= 0:
            raise ValueError("ClamAV queue_wait_seconds must be positive.")
        self._host = clean_host
        self._port = port
        self._timeout_seconds = timeout_seconds
        self._chunk_size = chunk_size
        self._max_scan_bytes = max_scan_bytes
        self._max_concurrent_scans = max_concurrent_scans
        self._queue_wait_seconds = queue_wait_seconds
        self._scan_slots = semaphore or threading.BoundedSemaphore(max_concurrent_scans)

    def _communicate_instream(self, content: bytes) -> str:
        deadline = time.monotonic() + self._timeout_seconds
        with socket.create_connection((self._host, self._port), timeout=self._timeout_seconds) as sock:
            sock.settimeout(self._timeout_seconds)
            sock.sendall(b"zINSTREAM\x00")
            for offset in range(0, len(content), self._chunk_size):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("ClamAV INSTREAM total scan deadline exceeded.")
                sock.settimeout(remaining)
                chunk = content[offset : offset + self._chunk_size]
                sock.sendall(struct.pack("!I", len(chunk)) + chunk)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("ClamAV INSTREAM total scan deadline exceeded.")
            sock.settimeout(remaining)
            sock.sendall(b"\x00\x00\x00\x00")
            chunks: list[bytes] = []
            total_reply = 0
            while total_reply < 4096:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("ClamAV response deadline exceeded.")
                sock.settimeout(remaining)
                part = sock.recv(1024)
                if not part:
                    break
                chunks.append(part)
                total_reply += len(part)
                if b"\x00" in part or b"\n" in part:
                    break
            return b"".join(chunks)[:4096].rstrip(b"\x00\r\n ").decode("utf-8", errors="replace")

    def scan_payload(self, content: bytes, extension: str) -> ScanResult:
        _ = extension
        if len(content) == 0:
            return ScanResult(
                status="scan_failed",
                engine="clamav",
                detail="Cannot malware-scan empty payload.",
            )
        if len(content) > self._max_scan_bytes:
            return ScanResult(
                status="scan_failed",
                engine="clamav",
                detail=f"Payload exceeds maximum ClamAV scan buffer ({self._max_scan_bytes} bytes).",
            )
        acquired = self._scan_slots.acquire(timeout=self._queue_wait_seconds)
        if not acquired:
            return ScanResult(
                status="scan_failed",
                engine="clamav",
                detail="ClamAV scan queue saturated; request rejected fail-closed.",
            )
        try:
            reply = self._communicate_instream(content).strip()
        except (OSError, ValueError) as exc:
            return ScanResult(
                status="scan_failed",
                engine="clamav",
                detail=f"ClamAV communication failed ({type(exc).__name__}).",
            )
        finally:
            self._scan_slots.release()

        if reply.endswith("OK"):
            return ScanResult(status="clean", engine="clamav")
        if reply.endswith("FOUND"):
            sig = reply.removeprefix("stream:").removesuffix("FOUND").strip() or "unknown_signature"
            return ScanResult(
                status="infected",
                engine="clamav",
                signature=sig,
                detail=f"Malware detected: {sig}",
            )
        return ScanResult(
            status="scan_failed",
            engine="clamav",
            detail=f"Unexpected ClamAV response: {reply[:120] or '<empty>'}",
        )

    def scan_bytes(self, content: bytes, extension: str) -> None:
        res = self.scan_payload(content, extension)
        if res.status == "infected":
            raise ValidationDomainError(res.detail or "Upload rejected: malware detected.")
        if res.status == "scan_failed":
            raise MalwareScannerUnavailableError(res.detail or "ClamAV malware scan failed.")


def run_malware_scan(scanner: MalwareScanner, content: bytes, extension: str) -> ScanResult:
    """Invoke scan_payload or adapt legacy custom MalwareScanner implementations cleanly."""
    scan_payload = getattr(scanner, "scan_payload", None)
    if callable(scan_payload):
        return scan_payload(content, extension)
    try:
        scanner.scan_bytes(content, extension)
        return ScanResult(status="clean", engine=type(scanner).__name__)
    except ValidationDomainError as exc:
        return ScanResult(status="infected", engine=type(scanner).__name__, detail=str(exc))
    except Exception as exc:
        return ScanResult(status="scan_failed", engine=type(scanner).__name__, detail=str(exc))


def build_malware_scanner(settings: Settings | None = None) -> MalwareScanner:
    """Return configured MalwareScanner implementation (fail closed in staging/production)."""
    cfg = settings or get_settings()
    if cfg.inherit_env in {"staging", "production"} and cfg.malware_scanner_mode == "dev_noop":
        raise RuntimeError(
            "DevNoOpMalwareScanner is strictly forbidden in staging and production environments."
        )
    if cfg.malware_scanner_mode == "clamav":
        if not cfg.clamav_host.strip():
            raise RuntimeError("MALWARE_SCANNER_MODE=clamav requires CLAMAV_HOST to be configured.")
        return ClamAVMalwareScanner(
            host=cfg.clamav_host,
            port=cfg.clamav_port,
            timeout_seconds=cfg.clamav_timeout_seconds,
            max_scan_bytes=min(max(cfg.max_upload_bytes, 1), 25 * 1024 * 1024),
            max_concurrent_scans=cfg.clamav_max_concurrent_scans,
            queue_wait_seconds=cfg.clamav_queue_wait_seconds,
            semaphore=get_shared_scan_semaphore(
                cfg.clamav_host,
                cfg.clamav_port,
                cfg.clamav_max_concurrent_scans,
            ),
        )
    return DevNoOpMalwareScanner()


class _AsyncChunkReader(Protocol):
    async def read(self, size: int = -1) -> bytes: ...


async def read_upload_bounded(
    upload: _AsyncChunkReader,
    max_bytes: int,
    chunk_size: int = 65536,
) -> bytes:
    """Stream an uploaded file in bounded chunks, rejecting oversized payloads before buffering."""
    if max_bytes <= 0:
        raise ValidationDomainError("Maximum upload limit must be positive.")
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(chunk_size)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise ValidationDomainError(
                f"Uploaded file exceeds maximum allowed size of {max_bytes} bytes."
            )
        chunks.append(chunk)
    return b"".join(chunks)


def validate_upload(
    filename: str,
    content_type: str | None,
    data: bytes,
    max_bytes: int,
    scanner: MalwareScanner | None = None,
    *,
    run_scanner: bool = True,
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
    mime_allowed = (
        mime == "application/octet-stream"
        or any(mime.startswith(prefix) for prefix in ALLOWED_MIME_PREFIXES)
        or (ext == ".docx" and mime == "application/zip")
    )
    if not mime_allowed:
        raise ValidationDomainError(f"Unsupported MIME type '{mime}'.")

    # Signature / structural verification beyond filename extension and MIME header
    if ext == ".pdf":
        if not data.lstrip().startswith(b"%PDF-"):
            raise ValidationDomainError("File does not carry a valid PDF signature.")
    elif ext == ".docx":
        if not data.startswith((b"PK\x03\x04", b"PK\x05\x06")):
            raise ValidationDomainError("File does not carry a valid DOCX/ZIP signature.")
        try:
            with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
                infos = zf.infolist()
                if len(infos) > MAX_DOCX_ZIP_ENTRIES:
                    raise ValidationDomainError("DOCX archive exceeds safe entry limit.")
                names = {info.filename for info in infos}
                if "word/document.xml" not in names:
                    raise ValidationDomainError("Uploaded .docx archive is missing word/document.xml.")
                total_uncompressed = 0
                actual_uncompressed = 0
                for info in infos:
                    if info.filename.startswith(("/", "\\")) or ".." in Path(info.filename).parts:
                        raise ValidationDomainError("DOCX archive contains unsafe entry paths.")
                    if info.file_size > 0 and info.compress_size <= 0:
                        raise ValidationDomainError("DOCX archive entry has invalid compressed size metadata.")
                    total_uncompressed += info.file_size
                    if total_uncompressed > MAX_DOCX_UNCOMPRESSED_BYTES:
                        raise ValidationDomainError("DOCX archive exceeds safe uncompressed size bound.")
                    if info.compress_size > 0 and (info.file_size / info.compress_size) > MAX_DOCX_COMPRESSION_RATIO:
                        raise ValidationDomainError("DOCX archive compression ratio exceeds safe bound.")
                    remaining_budget = MAX_DOCX_UNCOMPRESSED_BYTES - actual_uncompressed
                    with zf.open(info, "r") as stream:
                        entry_data = stream.read(remaining_budget + 1)
                    if len(entry_data) > remaining_budget:
                        raise ValidationDomainError("DOCX archive decompressed payload exceeds safe size bound.")
                    actual_uncompressed += len(entry_data)
        except zipfile.BadZipFile as exc:
            raise ValidationDomainError("Uploaded .docx file is corrupted or not a valid ZIP archive.") from exc
    elif ext in TEXT_EXTRACTABLE_EXTENSIONS:
        if b"\x00" in data:
            raise ValidationDomainError("Text upload contains unexpected null bytes.")
        if data.startswith((b"MZ", b"\x7fELF", b"%PDF-", b"PK\x03\x04")):
            raise ValidationDomainError("Binary file header does not match declared text document extension.")
        try:
            decoded_text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValidationDomainError(f"Uploaded {ext} file must be valid UTF-8 text.") from exc
        if ext == ".json":
            try:
                json.loads(decoded_text)
            except json.JSONDecodeError as exc:
                raise ValidationDomainError("Uploaded .json file is not valid UTF-8 JSON.") from exc
        elif ext == ".csv":
            try:
                list(csv.reader(io.StringIO(decoded_text)))
            except csv.Error as exc:
                raise ValidationDomainError("Uploaded .csv file is malformed CSV.") from exc

    if run_scanner:
        active_scanner = scanner or DevNoOpMalwareScanner()
        active_scanner.scan_bytes(data, ext)

    checksum = hashlib.sha256(data).hexdigest()
    storage_key = f"{uuid.uuid4()}{ext}"
    return storage_key, ext, mime, checksum
