"""Tests for Prompt 13 multi-format parsing, deterministic chunking, worker ingestion, security, and retrieval."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from docx import Document as DocxBuilder
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.core.config import Settings
from backend.app.ingestion.chunking import CHUNKER_VERSION, build_chunks_for_parsed_document
from backend.app.ingestion.parsers import (
    PARSER_VERSION,
    parse_csv_bytes,
    parse_document_bytes,
    parse_docx_bytes,
    parse_pdf_bytes,
)
from backend.app.main import create_app
from backend.app.models.knowledge import KnowledgeFact, SourceChunk
from backend.app.models.operations import BackgroundJob
from worker.runner import claim_and_process_next_job, process_single_job


def _make_pdf_bytes(pages_text: list[str]) -> bytes:
    """Build a minimal valid multi-page PDF without requiring external binaries or fonts."""
    objects: list[bytes] = []
    # Obj 1: Catalog, Obj 2: Pages, Obj 3: Font Helvetica
    page_ids: list[int] = []
    next_id = 4
    page_entries: list[tuple[int, int, str]] = []
    for txt in pages_text:
        p_id = next_id
        c_id = next_id + 1
        next_id += 2
        page_ids.append(p_id)
        page_entries.append((p_id, c_id, txt))

    kids_str = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    objects.append(
        f"2 0 obj\n<< /Type /Pages /Kids [{kids_str}] /Count {len(page_ids)} >>\nendobj\n".encode("ascii")
    )
    objects.append(
        b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n"
    )
    for p_id, c_id, txt in page_entries:
        escaped = txt.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT\n/F1 12 Tf\n72 720 Td\n({escaped}) Tj\nET\n".encode("latin-1", errors="replace")
        objects.append(
            (
                f"{p_id} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Resources << /Font << /F1 3 0 R >> >> /Contents {c_id} 0 R >>\nendobj\n"
            ).encode("ascii")
        )
        objects.append(
            f"{c_id} 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("ascii")
            + stream
            + b"endstream\nendobj\n"
        )

    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objects:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def _make_docx_bytes(sections: list[tuple[str, str]], table_rows: list[list[str]] | None = None) -> bytes:
    doc = DocxBuilder()
    for heading, body in sections:
        doc.add_heading(heading, level=1)
        doc.add_paragraph(body)
    if table_rows:
        tbl = doc.add_table(rows=len(table_rows), cols=len(table_rows[0]))
        for r_idx, row in enumerate(table_rows):
            for c_idx, val in enumerate(row):
                tbl.cell(r_idx, c_idx).text = val
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _make_app_client(tmp_path: Path, *, auto_dispatch: bool = True):
    db_file = tmp_path / "ingest.db"
    storage_dir = tmp_path / "storage"
    settings = Settings(
        inherit_env="test",
        database_url=f"sqlite:///{db_file.as_posix()}",
        local_storage_root=storage_dir.as_posix(),
        auth_provider_mode="dev_jwt",
        auth_jwt_secret="prompt13-ingestion-secret-key-32-bytes!",
        ai_provider_mode="mock",
        auto_dispatch_ingestion_in_api=auto_dispatch,
    )
    app = create_app(settings, init_sqlite_schema=True)
    return app, TestClient(app), settings


def _login(client: TestClient, email: str, name: str) -> tuple[dict[str, str], str]:
    resp = client.post("/api/v1/auth/dev-login", json={"email": email, "display_name": name})
    assert resp.status_code == 200
    data = resp.json()
    return {"Authorization": f"Bearer {data['access_token']}"}, data["user_id"]


def test_parsers_pdf_docx_csv_markdown_txt_provenance_and_bounds() -> None:
    """Verify supported format parsers, provenance preservation, and adversarial failure boundaries."""
    # 1. PDF multi-page provenance + max_pages limit
    pdf_bytes = _make_pdf_bytes(
        [
            "Ingress validates HMAC headers on port 443.",
            "Replay worker timeout is 30 seconds for sink flush.",
            "Third page beyond bound.",
        ]
    )
    parsed_pdf = parse_pdf_bytes(pdf_bytes, max_pages=2)
    assert parsed_pdf.parse_status == "parsed"
    assert parsed_pdf.parser_name == "pdf_pypdf"
    assert parsed_pdf.page_count == 3
    assert any("limit reached" in w for w in parsed_pdf.warnings)
    assert len(parsed_pdf.segments) == 2
    assert parsed_pdf.segments[0].page_number == 1
    assert parsed_pdf.segments[1].page_number == 2
    assert "[Page 2]" in parsed_pdf.normalized_text

    pdf_chunks = build_chunks_for_parsed_document(parsed_pdf)
    assert len(pdf_chunks) == 2
    for ch in pdf_chunks:
        assert parsed_pdf.normalized_text[ch.start_char : ch.end_char] == ch.content

    # Blank / image-only PDF -> no_meaningful_text
    blank_pdf = _make_pdf_bytes(["   "])
    parsed_blank = parse_pdf_bytes(blank_pdf)
    assert parsed_blank.parse_status == "no_meaningful_text"

    # Malformed PDF -> failed safely
    bad_pdf = parse_pdf_bytes(b"%PDF-1.4\ncorrupted-binary-stream")
    assert bad_pdf.parse_status == "failed"

    # 2. DOCX headings + table preservation + XXE / traversal protection
    docx_bytes = _make_docx_bytes(
        [("Auth Boundary", "Service validates short-lived JWTs with OIDC JWKS keys.")],
        table_rows=[["Component", "Owner"], ["Gateway", "Asha"]],
    )
    parsed_docx = parse_docx_bytes(docx_bytes)
    assert parsed_docx.parse_status == "parsed"
    assert any(seg.section_title == "Auth Boundary" for seg in parsed_docx.segments)
    assert "Component | Owner" in parsed_docx.normalized_text

    # XXE payload inside DOCX word/document.xml rejected by defusedxml
    xxe_buf = io.BytesIO()
    with zipfile.ZipFile(xxe_buf, "w") as zf:
        zf.writestr(
            "word/document.xml",
            '<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><root>&xxe;</root>',
        )
    parsed_xxe = parse_docx_bytes(xxe_buf.getvalue())
    assert parsed_xxe.parse_status == "failed"

    # ZIP path traversal rejected
    trav_buf = io.BytesIO()
    with zipfile.ZipFile(trav_buf, "w") as zf:
        zf.writestr("../evil.xml", "<root/>")
        zf.writestr("word/document.xml", "<w:document xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'/>")
    parsed_trav = parse_docx_bytes(trav_buf.getvalue())
    assert parsed_trav.parse_status == "failed"
    assert "unsafe entry paths" in (parsed_trav.error_message or "")

    # 3. CSV row & column provenance + empty detection
    csv_bytes = b"component,owner,status\nGateway,Asha,active\nReplayWorker,Rohan,blocked\n"
    parsed_csv = parse_csv_bytes(csv_bytes)
    assert parsed_csv.parse_status == "parsed"
    assert parsed_csv.segments[0].row_range == "rows 1-2; cols: component, owner, status"
    assert "Row 2: component=ReplayWorker | owner=Rohan | status=blocked" in parsed_csv.normalized_text

    assert parse_csv_bytes(b"   \n\n").parse_status == "no_meaningful_text"

    # 4. Markdown heading segments & null-byte binary rejection in TXT
    md_bytes = b"# Storage\nS3 bucket enforces KMS encryption.\n\n## Retention\nSnapshots persist 30 days."
    parsed_md = parse_document_bytes("arch.md", md_bytes)
    assert parsed_md.parse_status == "parsed"
    assert [s.section_title for s in parsed_md.segments] == ["Storage", "Retention"]
    assert parsed_md.parser_version == PARSER_VERSION

    assert parse_document_bytes("notes.txt", b"hello\x00world").parse_status == "failed"

    # 5. Compressed XML bomb exceeding MAX_DOCX_UNCOMPRESSED_BYTES fails closed cleanly
    from backend.app.core.errors import ValidationDomainError
    from backend.app.security.uploads import MAX_DOCX_UNCOMPRESSED_BYTES, validate_upload
    import pytest

    # Verify validate_upload accepts valid DOCX and parse_docx_bytes enforces decompressed stream bounds cleanly
    validate_upload("ok.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", docx_bytes, 1024 * 1024)
    # Build compressed bomb exceeding MAX_DOCX_UNCOMPRESSED_BYTES in actual payload (highly compressible XML)
    oversized_xml = "<w:document xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/main'><w:body>" + ("A" * (MAX_DOCX_UNCOMPRESSED_BYTES + 4096)) + "</w:body></w:document>"
    bomb_buf = io.BytesIO()
    with zipfile.ZipFile(bomb_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", oversized_xml)
    assert parse_docx_bytes(bomb_buf.getvalue()).parse_status == "failed"
    with pytest.raises(ValidationDomainError):
        validate_upload("bomb.docx", "application/zip", bomb_buf.getvalue(), 10 * 1024 * 1024)


def test_async_upload_auto_dispatch_uses_injected_settings(tmp_path: Path) -> None:
    """Verify run_async=True with auto_dispatch=True uses injected app Settings without global fallback errors."""
    app, client, settings = _make_app_client(tmp_path, auto_dispatch=True)
    h, _ = _login(client, "async@example.com", "Async User")
    org = client.post("/api/v1/organizations", json={"name": "Async Org", "slug": "async-org"}, headers=h).json()
    proj = client.post(
        f"/api/v1/organizations/{org['id']}/projects",
        json={"name": "Async Proj", "slug": "async-proj"},
        headers=h,
    ).json()
    base = f"/api/v1/organizations/{org['id']}/projects/{proj['id']}"
    up = client.post(
        f"{base}/documents",
        files={"file": ("async_doc.md", b"# Sync Boundary\nBackgroundTasks passes injected settings cleanly.", "text/markdown")},
        data={"title": "Async Spec", "auto_extract": "true", "run_async": "true"},
        headers=h,
    )
    assert up.status_code == 201, up.text
    doc_id = up.json()["id"]
    chunks = client.get(f"{base}/documents/{doc_id}/chunks", headers=h).json()
    assert len(chunks) == 1
    assert "BackgroundTasks passes injected settings cleanly." in chunks[0]["content"]
    jobs = client.get(f"{base}/jobs", headers=h).json()
    assert any(j["status"] == "succeeded" for j in jobs)

    # Forced reprocess to empty/blank text deletes prior stale chunks so chunk_count==0 matches DB rows
    from backend.app.integrations.storage import build_object_storage
    from backend.app.models.knowledge import Document, DocumentVersion, SourceRecordModel
    from backend.app.services.document_service import _persist_parsed_chunks

    with app.state.session_factory() as db:
        doc = db.scalar(select(Document).where(Document.id == doc_id))
        ver = db.scalar(select(DocumentVersion).where(DocumentVersion.document_id == doc_id))
        src = db.scalar(select(SourceRecordModel).where(SourceRecordModel.external_ref == doc_id))
        assert doc is not None and ver is not None and src is not None
        _persist_parsed_chunks(
            db,
            organization_id=org["id"],
            project_id=proj["id"],
            doc=doc,
            version=ver,
            source=src,
            raw_bytes=b"   ",
            ext=".md",
            actor_user_id=doc.uploaded_by_user_id,
            settings=settings,
            force=True,
        )
        db.commit()
    assert client.get(f"{base}/documents/{doc_id}/chunks", headers=h).json() == []
    _ = build_object_storage
    app.state.engine.dispose()


def test_end_to_end_ingestion_lifecycle_async_worker_chunks_and_security(tmp_path: Path) -> None:
    """Verify PDF/DOCX/CSV upload, async worker claiming, duplicates, cancellation, search & tenant isolation."""
    # Disable auto_dispatch so run_async=True tests genuine worker claiming & cancellation
    app, client, settings = _make_app_client(tmp_path, auto_dispatch=False)
    h_a, _ = _login(client, "lead_a@example.com", "Lead A")
    h_b, _ = _login(client, "lead_b@example.com", "Lead B")
    h_mem, mem_id = _login(client, "mem_a@example.com", "Member A")

    org_a = client.post("/api/v1/organizations", json={"name": "Org A", "slug": "org-a"}, headers=h_a).json()
    org_b = client.post("/api/v1/organizations", json={"name": "Org B", "slug": "org-b"}, headers=h_b).json()
    client.post(f"/api/v1/organizations/{org_a['id']}/members", json={"email": "mem_a@example.com"}, headers=h_a)
    proj_a = client.post(
        f"/api/v1/organizations/{org_a['id']}/projects",
        json={"name": "Alpha", "slug": "alpha"},
        headers=h_a,
    ).json()
    proj_b = client.post(
        f"/api/v1/organizations/{org_b['id']}/projects",
        json={"name": "Beta", "slug": "beta"},
        headers=h_b,
    ).json()
    client.post(
        f"/api/v1/organizations/{org_a['id']}/projects/{proj_a['id']}/members",
        json={"user_id": mem_id, "role": "member"},
        headers=h_a,
    )
    base_a = f"/api/v1/organizations/{org_a['id']}/projects/{proj_a['id']}"
    base_b = f"/api/v1/organizations/{org_b['id']}/projects/{proj_b['id']}"

    # Reject disguised executable and invalid DOCX archive
    assert (
        client.post(
            f"{base_a}/documents",
            files={"file": ("evil.txt", b"MZ\x90\x00binary", "text/plain")},
            headers=h_a,
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"{base_a}/documents",
            files={"file": ("bad.docx", b"not-a-zip-payload", "application/octet-stream")},
            headers=h_a,
        ).status_code
        == 422
    )

    # 1. Sync PDF upload -> parse -> chunk -> extract -> search chunk citation
    pdf_data = _make_pdf_bytes(
        [
            "Page one covers HTTP ingress verification.",
            "Page two defines QUORUM_MIN_NODES = 3 for cluster safety.",
        ]
    )
    up_pdf = client.post(
        f"{base_a}/documents",
        files={"file": ("cluster.pdf", pdf_data, "application/pdf")},
        data={"title": "Cluster Spec", "auto_extract": "true"},
        headers=h_a,
    )
    assert up_pdf.status_code == 201, up_pdf.text
    pdf_doc = up_pdf.json()
    assert pdf_doc["parse_status"] == "parsed"
    assert pdf_doc["extraction_status"] == "completed"
    assert pdf_doc["chunk_count"] == 2
    assert pdf_doc["parser_name"] == "pdf_pypdf"

    chunks_resp = client.get(f"{base_a}/documents/{pdf_doc['id']}/chunks", headers=h_a)
    assert chunks_resp.status_code == 200
    chunks = chunks_resp.json()
    assert len(chunks) == 2
    assert [c["page_number"] for c in chunks] == [1, 2]
    assert chunks[0]["chunker_version"] == CHUNKER_VERSION

    # Search returns chunk-level provenance location_label ("Page 2")
    search_pdf = client.get(f"{base_a}/knowledge/search?q=QUORUM_MIN_NODES", headers=h_a).json()
    assert any(hit.get("location_label") == "Page 2" and hit.get("chunk_id") == chunks[1]["id"] for hit in search_pdf)

    # Duplicate upload detection -> 409 Conflict with zero storage pollution
    dup_pdf = client.post(
        f"{base_a}/documents",
        files={"file": ("cluster_copy.pdf", pdf_data, "application/pdf")},
        headers=h_a,
    )
    assert dup_pdf.status_code == 409

    # Cross-tenant Org B cannot view Org A chunks or jobs (anti-enumeration 404)
    assert client.get(f"{base_a}/documents/{pdf_doc['id']}/chunks", headers=h_b).status_code == 404
    assert client.get(f"{base_a}/jobs", headers=h_b).status_code == 404

    # Idempotent reprocess without force does NOT duplicate chunks
    reproc = client.post(
        f"{base_a}/documents/{pdf_doc['id']}/reprocess",
        json={"auto_extract": True, "force": False, "run_async": False},
        headers=h_a,
    )
    assert reproc.status_code == 200
    assert len(client.get(f"{base_a}/documents/{pdf_doc['id']}/chunks", headers=h_a).json()) == 2

    # 2. Async DOCX upload + worker processing + tenant isolation
    docx_data = _make_docx_bytes(
        [("Failover Design", "Standby replica promotes automatically within 15 seconds.")]
    )
    up_docx = client.post(
        f"{base_a}/documents",
        files={
            "file": (
                "failover.docx",
                docx_data,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"title": "Failover Guide", "auto_extract": "true", "run_async": "true"},
        headers=h_mem,
    )
    assert up_docx.status_code == 201, up_docx.text
    docx_doc = up_docx.json()
    assert docx_doc["parse_status"] == "pending"
    assert docx_doc["extraction_status"] == "queued"
    job_id = docx_doc["latest_job_id"]
    assert job_id is not None

    # Before worker executes, unparsed queued source is NOT returned in search
    assert client.get(f"{base_a}/knowledge/search?q=replica+promotes", headers=h_a).json() == []

    # Wrong-org worker attempt cannot touch job
    assert process_single_job(app.state.session_factory, job_id, org_b["id"], settings=settings) == "not_found"
    # Correct-org worker processes job cleanly
    assert (
        claim_and_process_next_job(
            app.state.session_factory,
            retry_backoff_base_seconds=0.0,
            settings=settings,
        )
        == "succeeded"
    )

    docs_after = client.get(f"{base_a}/documents", headers=h_a).json()
    refreshed_docx = next(d for d in docs_after if d["id"] == docx_doc["id"])
    assert refreshed_docx["parse_status"] == "parsed"
    assert refreshed_docx["extraction_status"] == "completed"
    assert refreshed_docx["chunk_count"] >= 1

    # Search now hits extracted fact & DOCX chunk
    hits_docx = client.get(f"{base_a}/knowledge/search?q=replica+promotes", headers=h_a).json()
    assert any("Failover Design" in (h.get("location_label") or "") for h in hits_docx)

    # 3. Job cancellation lifecycle
    csv_data = b"service,owner\nBillingWorker,Meera\n"
    up_csv = client.post(
        f"{base_a}/documents",
        files={"file": ("owners.csv", csv_data, "text/csv")},
        data={"title": "Service Owners", "run_async": "true"},
        headers=h_a,
    )
    assert up_csv.status_code == 201
    csv_job_id = up_csv.json()["latest_job_id"]
    cancel_resp = client.post(f"{base_a}/jobs/{csv_job_id}/cancel", headers=h_a)
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["status"] == "cancelled"
    assert process_single_job(app.state.session_factory, csv_job_id, org_a["id"], settings=settings) == "cancelled"

    # Retry cancelled job via API -> moves back to retry_scheduled -> worker runs it -> CSV rows extracted!
    retry_resp = client.post(f"{base_a}/jobs/{csv_job_id}/retry", headers=h_a)
    assert retry_resp.status_code == 200
    assert retry_resp.json()["status"] == "retry_scheduled"
    assert process_single_job(app.state.session_factory, csv_job_id, org_a["id"], settings=settings) == "succeeded"
    csv_chunks = client.get(f"{base_a}/documents/{up_csv.json()['id']}/chunks", headers=h_a).json()
    assert len(csv_chunks) == 1
    assert "rows 1-1" in (csv_chunks[0]["row_range"] or "")

    # 4. Member revocation blocks further document & chunk visibility
    with app.state.session_factory() as db:
        from backend.app.models.tenancy import ProjectMember

        pm = db.scalar(
            select(ProjectMember).where(
                ProjectMember.organization_id == org_a["id"],
                ProjectMember.project_id == proj_a["id"],
                ProjectMember.user_id == mem_id,
            )
        )
        assert pm is not None
        db.delete(pm)
        db.commit()

    assert client.get(f"{base_a}/documents/{pdf_doc['id']}/chunks", headers=h_mem).status_code == 403
    assert client.get(f"{base_a}/knowledge/search?q=QUORUM_MIN_NODES", headers=h_mem).status_code == 403

    # Also verify Org B isolated completely from Org A docs
    assert client.get(f"{base_b}/knowledge/search?q=QUORUM_MIN_NODES", headers=h_b).json() == []
    app.state.engine.dispose()
