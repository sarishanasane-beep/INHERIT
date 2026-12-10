"""Document upload, immutable versioning, bounded parsing, chunking, and safe storage service."""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.app.core.config import Settings, get_settings
from backend.app.core.errors import AppError, ConflictError, ForbiddenError, ValidationDomainError
from backend.app.core.metrics import metrics_registry
from backend.app.db.base import utc_now
from backend.app.ingestion.chunking import CHUNKER_VERSION, build_chunks_for_parsed_document
from backend.app.ingestion.parsers import PARSER_VERSION, parse_document_bytes
from backend.app.integrations.storage import ObjectStorage, S3ObjectStorage
from backend.app.models.knowledge import Document, DocumentVersion, SourceChunk, SourceRecordModel
from backend.app.repositories.tenant import get_scoped_or_404
from backend.app.security.uploads import (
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


def _persist_parsed_chunks(
    db: Session,
    *,
    organization_id: str,
    project_id: str,
    doc: Document,
    version: DocumentVersion,
    source: SourceRecordModel,
    raw_bytes: bytes,
    ext: str,
    actor_user_id: str,
    settings: Settings,
    force: bool = False,
) -> tuple[DocumentVersion, SourceRecordModel, list[SourceChunk]]:
    """Run bounded parsing + deterministic chunking and persist idempotently."""
    parsed = parse_document_bytes(
        f"document{ext}",
        raw_bytes,
        max_pages=settings.max_parse_pages,
        max_chars=settings.max_extracted_chars,
        timeout_seconds=settings.parse_timeout_seconds,
    )
    now_dt = utc_now()
    version.parser_name = parsed.parser_name
    version.parser_version = parsed.parser_version
    version.chunker_version = CHUNKER_VERSION
    version.parse_status = parsed.parse_status
    version.page_count = parsed.page_count
    version.parsed_at = now_dt

    doc.parser_name = parsed.parser_name
    doc.parser_version = parsed.parser_version
    doc.parse_status = parsed.parse_status

    source.parser_name = parsed.parser_name
    source.parser_version = parsed.parser_version
    source.chunker_version = CHUNKER_VERSION
    source.content_checksum = parsed.content_checksum or version.checksum

    if parsed.parse_status == "failed":
        db.execute(
            delete(SourceChunk).where(
                SourceChunk.organization_id == organization_id,
                SourceChunk.project_id == project_id,
                SourceChunk.source_id == source.id,
            )
        )
        version.extracted_text = ""
        version.chunk_count = 0
        version.extraction_status = "failed"
        version.ingestion_error = (parsed.error_message or "Document parsing failed.")[:500]
        doc.chunk_count = 0
        doc.extraction_status = "failed"
        doc.processing_status = "parse_failed"
        doc.ingestion_error = version.ingestion_error
        source.content = ""
        source.processing_status = "parse_failed"
        db.flush()
        record_audit_log(
            db,
            organization_id,
            actor_user_id,
            "document.parse_failed",
            "document",
            doc.id,
            project_id=project_id,
            metadata={
                "version": version.version_number,
                "parser": parsed.parser_name,
                "error": version.ingestion_error,
            },
        )
        return version, source, []

    if parsed.parse_status == "no_meaningful_text":
        db.execute(
            delete(SourceChunk).where(
                SourceChunk.organization_id == organization_id,
                SourceChunk.project_id == project_id,
                SourceChunk.source_id == source.id,
            )
        )
        version.extracted_text = ""
        version.chunk_count = 0
        version.extraction_status = "skipped"
        version.ingestion_error = "No meaningful readable text was extracted from this document."
        doc.chunk_count = 0
        doc.extraction_status = "skipped"
        doc.processing_status = "no_meaningful_text"
        doc.ingestion_error = version.ingestion_error
        source.content = ""
        source.processing_status = "no_meaningful_text"
        db.flush()
        record_audit_log(
            db,
            organization_id,
            actor_user_id,
            "document.no_meaningful_text",
            "document",
            doc.id,
            project_id=project_id,
            metadata={"version": version.version_number, "parser": parsed.parser_name},
        )
        return version, source, []

    version.extracted_text = parsed.normalized_text
    version.ingestion_error = None
    doc.ingestion_error = None
    doc.processing_status = "processed"
    source.content = parsed.normalized_text
    source.processing_status = "ready"

    chunk_specs = build_chunks_for_parsed_document(parsed)
    existing_chunks = list(
        db.scalars(
            select(SourceChunk)
            .where(
                SourceChunk.organization_id == organization_id,
                SourceChunk.project_id == project_id,
                SourceChunk.source_id == source.id,
                SourceChunk.chunker_version == CHUNKER_VERSION,
            )
            .order_by(SourceChunk.chunk_index.asc())
        ).all()
    )

    if existing_chunks and not force and len(existing_chunks) == len(chunk_specs):
        matches_existing = all(
            ex.chunk_index == spec.chunk_index and ex.content_checksum == spec.content_checksum
            for ex, spec in zip(existing_chunks, chunk_specs)
        )
        if matches_existing:
            version.chunk_count = len(existing_chunks)
            doc.chunk_count = len(existing_chunks)
            db.flush()
            return version, source, existing_chunks

    for old_chunk in existing_chunks:
        db.delete(old_chunk)
    if existing_chunks:
        db.flush()

    created_chunks: list[SourceChunk] = []
    for spec in chunk_specs:
        chunk_row = SourceChunk(
            organization_id=organization_id,
            project_id=project_id,
            document_id=doc.id,
            document_version_id=version.id,
            source_id=source.id,
            chunk_index=spec.chunk_index,
            content=spec.content,
            content_checksum=spec.content_checksum,
            page_number=spec.page_number,
            section_title=spec.section_title,
            row_range=spec.row_range,
            start_char=spec.start_char,
            end_char=spec.end_char,
            token_estimate=spec.token_estimate,
            parser_version=parsed.parser_version,
            chunker_version=CHUNKER_VERSION,
        )
        db.add(chunk_row)
        created_chunks.append(chunk_row)

    version.chunk_count = len(created_chunks)
    doc.chunk_count = len(created_chunks)
    db.flush()

    record_audit_log(
        db,
        organization_id,
        actor_user_id,
        "document.parsed",
        "document",
        doc.id,
        project_id=project_id,
        metadata={
            "version": version.version_number,
            "parser": parsed.parser_name,
            "parser_version": parsed.parser_version,
            "chunks": len(created_chunks),
            "page_count": parsed.page_count,
        },
    )
    return version, source, created_chunks


def _get_or_create_source_for_version(
    db: Session,
    *,
    organization_id: str,
    project_id: str,
    doc: Document,
    version: DocumentVersion,
) -> SourceRecordModel:
    existing = db.scalar(
        select(SourceRecordModel).where(
            SourceRecordModel.organization_id == organization_id,
            SourceRecordModel.project_id == project_id,
            SourceRecordModel.external_ref == doc.id,
            SourceRecordModel.version == str(version.version_number),
        )
    )
    if existing is not None:
        return existing
    src = SourceRecordModel(
        organization_id=organization_id,
        project_id=project_id,
        source_type="overview" if doc.document_type == "overview" else "architecture_doc",
        title=f"{doc.title} (v{version.version_number})",
        content="",
        version=str(version.version_number),
        origin="observed_in_record",
        external_ref=doc.id,
        processing_status="queued",
    )
    db.add(src)
    db.flush()
    return src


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
    allow_duplicate: bool = False,
    run_async: bool = False,
) -> tuple[Document, DocumentVersion, SourceRecordModel | None]:
    """Validate, scan for malware, store bytes safely, parse/chunk, and register a SourceRecord."""
    settings = get_settings()
    storage_key, ext, mime, checksum = validate_upload(
        filename=filename,
        content_type=content_type,
        data=data,
        max_bytes=max_bytes if max_bytes is not None else settings.max_upload_bytes,
        run_scanner=False,
    )

    if existing_document_id:
        existing_doc = get_scoped_or_404(
            db, Document, existing_document_id, organization_id, project_id, "Document not found."
        )
        if not allow_duplicate and existing_doc.checksum == checksum and existing_doc.scan_status == "clean":
            raise ConflictError(
                "Duplicate upload rejected: uploaded file matches the current version checksum."
            )
    elif not allow_duplicate:
        duplicate_doc = db.scalar(
            select(Document).where(
                Document.organization_id == organization_id,
                Document.project_id == project_id,
                Document.checksum == checksum,
                Document.scan_status == "clean",
            )
        )
        if duplicate_doc is not None:
            raise ConflictError(
                f"Duplicate upload rejected: identical file content already exists as '{duplicate_doc.title}'."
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
            initial_processing_status = "quarantined_pending_scan"
            initial_parse_status = "quarantined"
        elif run_async:
            initial_processing_status = "queued_for_ingestion"
            initial_parse_status = "pending"
        else:
            initial_processing_status = "processing"
            initial_parse_status = "pending"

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
            doc.processing_status = initial_processing_status
            doc.parse_status = initial_parse_status
            doc.extraction_status = "pending"
            doc.chunk_count = 0
            doc.ingestion_error = None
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
                processing_status=initial_processing_status,
                parse_status=initial_parse_status,
                extraction_status="pending",
                chunk_count=0,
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
            extracted_text="",
            parse_status=initial_parse_status,
            extraction_status="pending",
            uploaded_by_user_id=user_id,
            scan_status=scan_status,
            scan_engine=scan_engine,
            scan_signature=scan_signature,
            scan_checksum=scan_checksum,
            scan_checked_at=scan_checked_at,
        )
        db.add(version)
        db.flush()

        source: SourceRecordModel | None = None
        if not defer_scan_to_quarantine:
            source = _get_or_create_source_for_version(
                db, organization_id=organization_id, project_id=project_id, doc=doc, version=version
            )
            if not run_async:
                _persist_parsed_chunks(
                    db,
                    organization_id=organization_id,
                    project_id=project_id,
                    doc=doc,
                    version=version,
                    source=source,
                    raw_bytes=data,
                    ext=ext,
                    actor_user_id=user_id,
                    settings=settings,
                )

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
                "parse_status": doc.parse_status,
            },
        )
        return doc, version, source
    except Exception:
        storage.delete_bytes(organization_id, storage_key)
        raise


def ingest_stored_document_version(
    db: Session,
    storage: ObjectStorage,
    organization_id: str,
    project_id: str,
    document_id: str,
    version_number: int,
    *,
    actor_user_id: str,
    force_reprocess: bool = False,
) -> tuple[Document, DocumentVersion, SourceRecordModel, list[SourceChunk]]:
    """Run idempotent parsing and chunking for a stored, verified-clean document version."""
    settings = get_settings()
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
    if (
        version.scan_status != "clean"
        or not version.scan_checksum
        or version.scan_checksum != version.checksum
    ):
        raise ConflictError(
            f"Cannot ingest document version v{version_number}: malware scan_status is '{version.scan_status}'."
        )

    raw_bytes = storage.get_bytes(organization_id, version.storage_key)
    actual_checksum = hashlib.sha256(raw_bytes).hexdigest()
    if actual_checksum != version.checksum:
        version.parse_status = "failed"
        version.ingestion_error = "Stored object digest does not match recorded checksum."
        doc.parse_status = "failed"
        doc.ingestion_error = version.ingestion_error
        doc.processing_status = "parse_failed"
        db.flush()
        raise ConflictError("Stored object digest does not match recorded document version checksum.")

    source = _get_or_create_source_for_version(
        db, organization_id=organization_id, project_id=project_id, doc=doc, version=version
    )

    if (
        not force_reprocess
        and version.parse_status == "parsed"
        and version.parser_version == PARSER_VERSION
        and version.chunker_version == CHUNKER_VERSION
        and source.processing_status == "ready"
    ):
        existing_chunks = list(
            db.scalars(
                select(SourceChunk)
                .where(
                    SourceChunk.organization_id == organization_id,
                    SourceChunk.project_id == project_id,
                    SourceChunk.source_id == source.id,
                    SourceChunk.chunker_version == CHUNKER_VERSION,
                )
                .order_by(SourceChunk.chunk_index.asc())
            ).all()
        )
        if existing_chunks:
            return doc, version, source, existing_chunks

    ext = Path(version.storage_key).suffix.lower() or ".txt"
    _, source, chunks = _persist_parsed_chunks(
        db,
        organization_id=organization_id,
        project_id=project_id,
        doc=doc,
        version=version,
        source=source,
        raw_bytes=raw_bytes,
        ext=ext,
        actor_user_id=actor_user_id,
        settings=settings,
        force=force_reprocess,
    )
    return doc, version, source, chunks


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
    settings = get_settings()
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
        source = _get_or_create_source_for_version(
            db, organization_id=organization_id, project_id=project_id, doc=doc, version=version
        )
        _persist_parsed_chunks(
            db,
            organization_id=organization_id,
            project_id=project_id,
            doc=doc,
            version=version,
            source=source,
            raw_bytes=raw_bytes,
            ext=ext or ".txt",
            actor_user_id=actor_user_id,
            settings=settings,
        )
        audit_action = "document.malware_scan_clean"
    elif result.status == "infected":
        metrics_registry.increment("malware_detections_total")
        doc.processing_status = "quarantined_infected"
        doc.parse_status = "quarantined"
        version.parse_status = "quarantined"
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


def list_document_chunks(
    db: Session,
    organization_id: str,
    project_id: str,
    document_id: str,
    *,
    version_number: int | None = None,
    limit: int = 100,
    offset: int = 0,
) -> tuple[Document, DocumentVersion, list[SourceChunk]]:
    """Return bounded chunks for the requested (or current) document version."""
    doc = get_scoped_or_404(
        db, Document, document_id, organization_id, project_id, "Document not found."
    )
    target_ver_num = version_number if version_number is not None else doc.current_version
    version = db.scalar(
        select(DocumentVersion).where(
            DocumentVersion.organization_id == organization_id,
            DocumentVersion.project_id == project_id,
            DocumentVersion.document_id == doc.id,
            DocumentVersion.version_number == target_ver_num,
        )
    )
    if version is None:
        raise ValidationDomainError("Document version not found.")
    chunks = list(
        db.scalars(
            select(SourceChunk)
            .where(
                SourceChunk.organization_id == organization_id,
                SourceChunk.project_id == project_id,
                SourceChunk.document_version_id == version.id,
            )
            .order_by(SourceChunk.chunk_index.asc())
            .limit(limit)
            .offset(offset)
        ).all()
    )
    return doc, version, chunks


def delete_project_document(
    db: Session,
    storage: ObjectStorage,
    organization_id: str,
    project_id: str,
    user_id: str,
    document_id: str,
) -> dict[str, str]:
    """Delete a logical document, its versions, chunks, and stored object bytes while preserving audit logs."""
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

    db.execute(
        delete(SourceChunk).where(
            SourceChunk.organization_id == organization_id,
            SourceChunk.project_id == project_id,
            SourceChunk.document_id == doc.id,
        )
    )
    db.flush()

    for source in db.scalars(
        select(SourceRecordModel).where(
            SourceRecordModel.organization_id == organization_id,
            SourceRecordModel.project_id == project_id,
            SourceRecordModel.external_ref == doc.id,
        )
    ).all():
        source.processing_status = "source_document_deleted"
        source.content = ""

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
