# INHERIT — Document Processing and Upload Security Review (Workstream G)

## Controls Implemented & Verified
1. **Extension & MIME Allowlist (`backend/app/security/uploads.py`):** Restricts uploads to `.txt`, `.md`, `.json`, `.csv`, `.yaml`, `.yml`, `.pdf`, `.py`, `.ts`, `.tsx` and matching safe MIME prefixes. Rejects `.exe` and disallowed types (`422`).
2. **File Signature & Structural Checks:**
   - `.pdf` payloads must start with `%PDF-` magic bytes (blocks spoofed HTML/scripts renamed `.pdf`).
   - `.json` payloads must decode as valid UTF-8 JSON.
   - Text extensions reject embedded NUL bytes (`\x00`).
3. **Size Limits & Integrity:** Enforces `MAX_UPLOAD_BYTES` (`10 MiB` default), rejects `0`-byte files, and computes SHA-256 checksums per `DocumentVersion`.
4. **Safe Storage & Download Headers (`backend/app/integrations/storage.py`):**
   - Client filenames are never used as storage paths; randomized UUID keys (`<uuid><ext>`) are generated and path traversal is rejected via `resolve().is_relative_to(root)`.
   - Downloads enforce `Content-Disposition: attachment; filename="<doc_id>"` and `X-Content-Type-Options: nosniff`.
5. **Rollback Cleanup (`backend/app/services/document_service.py`):** If DB persistence fails after `storage.put_bytes`, `storage.delete_bytes` removes the orphaned object automatically (`test_upload_signature_and_storage_rollback`).
6. **Honest Boundaries:**
   - `DevNoOpMalwareScanner` is a development placeholder; no antivirus engine (e.g., ClamAV) is installed. Uploaded files are **not** claimed to be virus-scanned.
   - Binary `.pdf` uploads are stored safely with `processing_status="stored_pending_binary_extraction"` rather than fabricating extracted text.
