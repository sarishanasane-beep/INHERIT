"""Document upload, immutable versioning, and safe storage service."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.integrations.storage import ObjectStorage
from backend.app.models.knowledge import Document, DocumentVersion, SourceRecordModel
from backend.app.repositories.tenant import get_scoped_or_404
from backend.app.security.uploads import TEXT_EXTRACTABLE_EXTENSIONS, validate_upload
from backend.app.services.audit import record_audit_log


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
) -> tuple[Document, DocumentVersion, SourceRecordModel]:
    """Validate, store bytes safely, version the document, and register a SourceRecord."""
    settings = get_settings()
    storage_key, ext, mime, checksum = validate_upload(
        filename=filename,
        content_type=content_type,
        data=data,
        max_bytes=max_bytes if max_bytes is not None else settings.max_upload_bytes,
    )
    storage.put_bytes(organization_id, storage_key, data)
    try:
        if ext in TEXT_EXTRACTABLE_EXTENSIONS:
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
        )
        db.add(version)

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
            metadata={"version": next_version, "mime_type": mime, "size": len(data)},
        )
        return doc, version, source
    except Exception:
        storage.delete_bytes(organization_id, storage_key)
        raise


def download_project_document(
    db: Session,
    storage: ObjectStorage,
    organization_id: str,
    project_id: str,
    document_id: str,
) -> tuple[Document, bytes]:
    """Fetch authorized document metadata and raw bytes."""
    doc = get_scoped_or_404(
        db, Document, document_id, organization_id, project_id, "Document not found."
    )
    data = storage.get_bytes(organization_id, doc.storage_key)
    return doc, data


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
