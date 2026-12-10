"""Document upload, immutable versioning, and safe storage service."""

from __future__ import annotations

import hashlib
import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.errors import AppError, ConflictError, ForbiddenError, ValidationDomainError
from backend.app.core.metrics import metrics_registry
from backend.app.db.base import utc_now
from backend.app.integrations.storage import ObjectStorage, S3ObjectStorage
from backend.app.models.knowledge import Document, DocumentVersion, SourceRecordModel
from backend.app.repositories.tenant import get_scoped_or_404
from backend.app.security.uploads import (
    TEXT_EXTRACTABLE_EXTENSIONS,
    MalwareScanner,
    MalwareScannerUnavailableError,
    ScanResult,
    build_malware_scanner,
    run_malware_scan,
    validate_upload,
)
from backend.app.services.audit import record_audit_log

logger = logging.getLogger("inherit.documents")

ALLOWED_SCAN_TRANSITIONS: dict[str, set[str]] = {
    "pending_scan": {"scanning"},
    "scanning": {"clean", "infected", "scan_failed"},
    "scan_failed": {"scanning"},
    "infected": set(),
    "clean": set(),
}


def validate_scan_transition(
    current_status: str,
    target_status: str,
    *,
    is_retry: bool = False,
) -> None:
    """Enforce the malware scan state machine; infected is terminal and retries must be explicit."""
    allowed = ALLOWED_SCAN_TRANSITIONS.get(current_status, set())
    if target_status not in allowed:
        raise ConflictError(
            f"Illegal malware scan state transition from '{current_status}' to '{target_status}'."
        )
    if current_status == "scan_failed" and target_status == "scanning" and not is_retry:
        raise ConflictError(
            "Transition from 'scan_failed' to 'scanning' requires an explicit retry action."
        )


def upload_project_document(
    db: Session,
    storage: ObjectStorage,
    organization_id: str,
    project_id: str,
    user_id: str,
    filename: str,
    content_type: str | None,
    data: bytes,
    title: str | None = None,
    description: str = "",
    document_type: str = "technical_doc",
    existing_document_id: str | None = None,
    max_bytes: int | None = None,
    scanner: MalwareScanner | None = None,
    defer_scan_to_quarantine: bool = False,
    pre_scanned_result: ScanResult | None = None,
    pre_scanned_checksum: str | None = None,
) -> tuple[Document, DocumentVersion, SourceRecordModel | None]:
    """Validate, scan for malware, store bytes safely, version the document, and register a SourceRecord."""
    settings = get_settings()
    storage_key, ext, mime, checksum = validate_upload(
        filename=filename,
        content_type=content_type,
        data=data,
        max_bytes=max_bytes if max_bytes is not None else settings.max_upload_bytes,
        run_scanner=False,
    )

    if defer_scan_to_quarantine:
        scan_result: ScanResult | None = None
        scan_status = "pending_scan"
        scan_engine: str | None = None
        scan_signature: str | None = None
        scan_checksum: str | None = None
        scan_checked_at = None
    else:
        if pre_scanned_result is not None:
            if not pre_scanned_checksum or pre_scanned_checksum != checksum:
                raise ConflictError("Pre-scanned content digest does not match uploaded payload.")
            scan_result = pre_scanned_result
        else:
            active_scanner = scanner or build_malware_scanner(settings)
            scan_result = run_malware_scan(active_scanner, data, ext)
        scan_checked_at = utc_now()
        if scan_result.status == "infected":
            metrics_registry.increment("malware_detections_total")
            record_audit_log(
                db,
                organization_id,
                user_id,
                "document.malware_detected",
                "document",
                existing_document_id or storage_key,
                project_id=project_id,
                metadata={
                    "engine": scan_result.engine,
                    "signature": scan_result.signature or "unknown",
                    "mime_type": mime,
                    "size": len(data),
                },
            )
            db.flush()
            logger.warning(
                "document_malware_rejected",
                extra={
                    "extra_fields": {
                        "organization_id": organization_id,
                        "project_id": project_id,
                        "engine": scan_result.engine,
                        "signature": scan_result.signature or "unknown",
                    }
                },
            )
            raise ValidationDomainError(
                f"Upload rejected: malware detected ({scan_result.signature or 'unsafe content'})."
            )
        if scan_result.status == "scan_failed":
            metrics_registry.increment("malware_scan_failures_total")
            record_audit_log(
                db,
                organization_id,
                user_id,
                "document.malware_scan_failed",
                "document",
                existing_document_id or storage_key,
                project_id=project_id,
                metadata={
                    "engine": scan_result.engine,
                    "detail": scan_result.detail[:160],
                },
            )
            db.flush()
            logger.warning(
                "document_malware_scan_failed",
                extra={
                    "extra_fields": {
                        "organization_id": organization_id,
                        "project_id": project_id,
                        "engine": scan_result.engine,
                    }
                },
            )
            raise MalwareScannerUnavailableError(
                "Malware scanner unavailable; upload rejected fail-closed."
            )
        metrics_registry.increment("malware_scans_clean_total")
        scan_status = "clean"
        scan_engine = scan_result.engine
        scan_signature = None
        scan_checksum = checksum

    storage.put_bytes(organization_id, storage_key, data)
    try:
        if defer_scan_to_quarantine:
            extracted_text = ""
            processing_status = "quarantined_pending_scan"
        elif ext in TEXT_EXTRACTABLE_EXTENSIONS:
            extracted_text = data.decode("utf-8", errors="replace")
            processing_status = "processed"
        else:
            extracted_text = ""
            processing_status = "stored_pending_binary_extraction"

        if existing_document_id:
            doc = get_scoped_or_404(
                db, Document, existing_document_id, organization_id, project_id, "Document not found."
            )
            next_version = doc.current_version + 1
            doc.current_version = next_version
            doc.mime_type = mime
            doc.file_size = len(data)
            doc.checksum = checksum
            doc.storage_key = storage_key
            doc.processing_status = processing_status
            doc.scan_status = scan_status
            doc.scan_engine = scan_engine
            doc.scan_signature = scan_signature
            doc.scan_checksum = scan_checksum
            doc.scan_checked_at = scan_checked_at
        else:
            doc = Document(
                organization_id=organization_id,
                project_id=project_id,
                title=(title or filename)[:300],
                description=description,
                document_type=document_type,
                uploaded_by_user_id=user_id,
                current_version=1,
                mime_type=mime,
                file_size=len(data),
                checksum=checksum,
                storage_key=storage_key,
                processing_status=processing_status,
                scan_status=scan_status,
                scan_engine=scan_engine,
                scan_signature=scan_signature,
                scan_checksum=scan_checksum,
                scan_checked_at=scan_checked_at,
            )
            db.add(doc)
            db.flush()
            next_version = 1

        version = DocumentVersion(
            organization_id=organization_id,
            project_id=project_id,
            document_id=doc.id,
            version_number=next_version,
            storage_key=storage_key,
            checksum=checksum,
            file_size=len(data),
            extracted_text=extracted_text,
            uploaded_by_user_id=user_id,
            scan_status=scan_status,
            scan_engine=scan_engine,
            scan_signature=scan_signature,
            scan_checksum=scan_checksum,
            scan_checked_at=scan_checked_at,
        )
        db.add(version)

        source: SourceRecordModel | None = None
        if not defer_scan_to_quarantine:
            source_content = (
                extracted_text
                if extracted_text.strip()
                else f"Binary document '{doc.title}' ({mime}, {len(data)} bytes); text extraction pending."
            )
            source = SourceRecordModel(
                organization_id=organization_id,
                project_id=project_id,
                source_type="overview" if document_type == "overview" else "architecture_doc",
                title=f"{doc.title} (v{next_version})",
                content=source_content,
                version=str(next_version),
                origin="observed_in_record",
                external_ref=doc.id,
                processing_status=processing_status,
            )
            db.add(source)
        db.flush()

        record_audit_log(
            db,
            organization_id,
            user_id,
            "document.uploaded",
            "document",
            doc.id,
            project_id=project_id,
            metadata={
                "version": next_version,
                "mime_type": mime,
                "size": len(data),
                "scan_status": scan_status,
                "scan_engine": scan_engine or "pending",
            },
        )
        return doc, version, source
    except Exception:
        storage.delete_bytes(organization_id, storage_key)
        raise


def _assert_document_clean(
    db: Session,
    doc: Document,
    organization_id: str,
    project_id: str,
) -> DocumentVersion | None:
    """Enforce fail-closed malware scan gate AND digest match before download or URL signing."""
    current_ver = db.scalar(
        select(DocumentVersion).where(
            DocumentVersion.organization_id == organization_id,
            DocumentVersion.project_id == project_id,
            DocumentVersion.document_id == doc.id,
            DocumentVersion.version_number == doc.current_version,
        )
    )
    effective_status = current_ver.scan_status if current_ver is not None else doc.scan_status
    if doc.scan_status != "clean" or effective_status != "clean":
        status_label = effective_status if effective_status != "clean" else doc.scan_status
        raise ForbiddenError(
            f"Document download is blocked because malware scan_status is '{status_label}'."
        )
    if not doc.scan_checksum or doc.scan_checksum != doc.checksum:
        raise ForbiddenError(
            "Document download is blocked because scan checksum does not match stored content."
        )
    if current_ver is not None and (
        not current_ver.scan_checksum or current_ver.scan_checksum != current_ver.checksum
    ):
        raise ForbiddenError(
            "Document download is blocked because current version scan digest is invalid or stale."
        )
    return current_ver


def run_document_version_scan(
    db: Session,
    storage: ObjectStorage,
    organization_id: str,
    project_id: str,
    document_id: str,
    version_number: int,
    *,
    scanner: MalwareScanner,
    actor_user_id: str,
    is_retry: bool = False,
) -> DocumentVersion:
    """Scan a quarantined DocumentVersion enforcing strict transitions and digest binding."""
    doc = get_scoped_or_404(
        db, Document, document_id, organization_id, project_id, "Document not found."
    )
    version = db.scalar(
        select(DocumentVersion).where(
            DocumentVersion.organization_id == organization_id,
            DocumentVersion.project_id == project_id,
            DocumentVersion.document_id == doc.id,
            DocumentVersion.version_number == version_number,
        )
    )
    if version is None:
        raise ValidationDomainError("Document version not found.")

    validate_scan_transition(version.scan_status, "scanning", is_retry=is_retry)
    version.scan_status = "scanning"
    version.scan_checksum = None
    if doc.current_version == version.version_number:
        doc.scan_status = "scanning"
        doc.scan_checksum = None
    db.flush()

    raw_bytes = storage.get_bytes(organization_id, version.storage_key)
    actual_checksum = hashlib.sha256(raw_bytes).hexdigest()
    if actual_checksum != version.checksum:
        version.scan_status = "scan_failed"
        version.scan_engine = "integrity_check"
        version.scan_signature = "checksum_mismatch"
        version.scan_checksum = None
        version.scan_checked_at = utc_now()
        if doc.current_version == version.version_number:
            doc.scan_status = "scan_failed"
            doc.scan_engine = "integrity_check"
            doc.scan_signature = "checksum_mismatch"
            doc.scan_checksum = None
            doc.scan_checked_at = version.scan_checked_at
            doc.processing_status = "quarantined_scan_failed"
        db.flush()
        raise ConflictError("Stored object digest does not match recorded document version checksum.")

    ext = "." + version.storage_key.rsplit(".", 1)[-1].lower() if "." in version.storage_key else ""
    result = run_malware_scan(scanner, raw_bytes, ext)
    checked_at = utc_now()
    validate_scan_transition("scanning", result.status)

    version.scan_status = result.status
    version.scan_engine = result.engine
    version.scan_signature = result.signature
    version.scan_checksum = actual_checksum if result.status == "clean" else None
    version.scan_checked_at = checked_at
    if doc.current_version == version.version_number:
        doc.scan_status = result.status
        doc.scan_engine = result.engine
        doc.scan_signature = result.signature
        doc.scan_checksum = version.scan_checksum
        doc.scan_checked_at = checked_at

    if result.status == "clean":
        metrics_registry.increment("malware_scans_clean_total")
        if ext in TEXT_EXTRACTABLE_EXTENSIONS:
            version.extracted_text = raw_bytes.decode("utf-8", errors="replace")
            doc.processing_status = "processed"
        else:
            doc.processing_status = "stored_pending_binary_extraction"
        source = SourceRecordModel(
            organization_id=organization_id,
            project_id=project_id,
            source_type="overview" if doc.document_type == "overview" else "architecture_doc",
            title=f"{doc.title} (v{version.version_number})",
            content=(
                version.extracted_text
                if version.extracted_text.strip()
                else f"Binary document '{doc.title}' ({doc.mime_type}, {version.file_size} bytes); text extraction pending."
            ),
            version=str(version.version_number),
            origin="observed_in_record",
            external_ref=doc.id,
            processing_status=doc.processing_status,
        )
        db.add(source)
        audit_action = "document.malware_scan_clean"
    elif result.status == "infected":
        metrics_registry.increment("malware_detections_total")
        doc.processing_status = "quarantined_infected"
        audit_action = "document.malware_detected"
    else:
        metrics_registry.increment("malware_scan_failures_total")
        doc.processing_status = "quarantined_scan_failed"
        audit_action = "document.malware_scan_failed"

    db.flush()
    record_audit_log(
        db,
        organization_id,
        actor_user_id,
        audit_action,
        "document",
        doc.id,
        project_id=project_id,
        metadata={
            "version": version.version_number,
            "scan_status": result.status,
            "scan_engine": result.engine,
            "signature": result.signature,
        },
    )
    return version


def download_project_document(
    db: Session,
    storage: ObjectStorage,
    organization_id: str,
    project_id: str,
    document_id: str,
) -> tuple[Document, bytes]:
    """Fetch authorized clean document metadata and raw bytes."""
    doc = get_scoped_or_404(
        db, Document, document_id, organization_id, project_id, "Document not found."
    )
    _assert_document_clean(db, doc, organization_id, project_id)
    data = storage.get_bytes(organization_id, doc.storage_key)
    return doc, data


def generate_document_download_url(
    db: Session,
    storage: ObjectStorage,
    organization_id: str,
    project_id: str,
    document_id: str,
    expires_in: int | None = None,
) -> tuple[Document, str, int]:
    """Issue a short-lived signed S3 download URL for an authorized clean document."""
    doc = get_scoped_or_404(
        db, Document, document_id, organization_id, project_id, "Document not found."
    )
    _assert_document_clean(db, doc, organization_id, project_id)
    if not isinstance(storage, S3ObjectStorage):
        raise AppError(
            "signed_url_unsupported",
            "Signed object URLs require S3 object storage.",
            status_code=400,
        )
    settings = get_settings()
    ttl = expires_in if expires_in is not None else settings.s3_signed_url_expiry_seconds
    url = storage.generate_presigned_download_url(
        organization_id,
        doc.storage_key,
        filename=doc.title,
        expires_in=ttl,
    )
    return doc, url, ttl


def list_document_versions(
    db: Session,
    organization_id: str,
    project_id: str,
    document_id: str,
) -> list[DocumentVersion]:
    """Return preserved version history for a document."""
    get_scoped_or_404(
        db, Document, document_id, organization_id, project_id, "Document not found."
    )
    return list(
        db.scalars(
            select(DocumentVersion)
            .where(
                DocumentVersion.organization_id == organization_id,
                DocumentVersion.project_id == project_id,
                DocumentVersion.document_id == document_id,
            )
            .order_by(DocumentVersion.version_number.desc())
        ).all()
    )


def delete_project_document(
    db: Session,
    storage: ObjectStorage,
    organization_id: str,
    project_id: str,
    user_id: str,
    document_id: str,
) -> dict[str, str]:
    """Delete a logical document, its versions, and stored object bytes while preserving audit logs."""
    doc = get_scoped_or_404(
        db, Document, document_id, organization_id, project_id, "Document not found."
    )
    versions = list(
        db.scalars(
            select(DocumentVersion).where(
                DocumentVersion.organization_id == organization_id,
                DocumentVersion.project_id == project_id,
                DocumentVersion.document_id == doc.id,
            )
        ).all()
    )
    storage_keys = {doc.storage_key} | {v.storage_key for v in versions}
    doc_title = doc.title

    for source in db.scalars(
        select(SourceRecordModel).where(
            SourceRecordModel.organization_id == organization_id,
            SourceRecordModel.project_id == project_id,
            SourceRecordModel.external_ref == doc.id,
        )
    ).all():
        source.processing_status = "source_document_deleted"

    for v in versions:
        db.delete(v)
    db.flush()
    db.delete(doc)
    db.flush()

    record_audit_log(
        db,
        organization_id,
        user_id,
        "document.deleted",
        "document",
        document_id,
        project_id=project_id,
        metadata={"title": doc_title, "versions_removed": len(versions)},
    )
    for key in storage_keys:
        if key:
            storage.delete_bytes(organization_id, key)
    return {"status": "deleted", "document_id": document_id}
