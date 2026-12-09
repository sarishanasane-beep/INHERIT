# INHERIT — Private S3 / R2 Object Storage Setup

## 1. Implementation Summary

[S3ObjectStorage](file:///D:/Projects/INHERIT/backend/app/integrations/storage.py) implements the [ObjectStorage](file:///D:/Projects/INHERIT/backend/app/integrations/storage.py) boundary using an S3-compatible client (`boto3` when installed via `pip install .[staging]`):
- **Strict Tenant Key Prefixing:** `_object_key(organization_id, storage_key)` validates single safe filename segments (rejecting `/`, `\`, `..`) and scopes objects to `<organization_id>/<storage_key>`.
- **Encryption at Rest:** Every `put_object` and presigned `put_object` attaches `ServerSideEncryption: "aws:kms"` + `SSEKMSKeyId` when `S3_KMS_KEY_ID` is set, or `"AES256"` otherwise.
- **No Public ACLs:** Public `ACL` headers are never attached; direct public bucket access remains disabled.
- **Short-Lived Signed URLs:** `generate_presigned_download_url` (`GET /api/v1/organizations/{org_id}/projects/{project_id}/documents/{doc_id}/download-url`) and `generate_presigned_upload_url` strictly enforce `1 <= expires_in <= 300` seconds (default `120` s), sanitize download filenames against CRLF header injection, and require project membership plus `scan_status == "clean"`.
- **Upload Failure Cleanup:** If database persistence fails after `storage.put_bytes(...)`, [document_service.py](file:///D:/Projects/INHERIT/backend/app/services/document_service.py) immediately calls `delete_bytes(...)`.

---

## 2. Bucket Provisioning Checklist

1. Create a **single private staging bucket** (e.g. `inherit-staging-documents`).
2. Enable **Block All Public Access** at bucket and account level.
3. Enable **Bucket Versioning** and default **Server-Side Encryption** (SSE-KMS or AES256 / R2 managed encryption).
4. Configure lifecycle rules:
   - Expire incomplete multipart uploads after `1–7 days`.
   - Retain noncurrent versions `30–90 days` before archival/expiration to match recovery objectives.
5. Attach least-privilege IAM policy scoped exclusively to `arn:aws:s3:::<BUCKET>/*` permitting only `s3:PutObject`, `s3:GetObject`, `s3:DeleteObject`, and KMS `kms:GenerateDataKey` / `kms:Decrypt` (if using KMS CMK).

---

## 3. Verification Status

- **Verified locally (mocked `FakeS3Client`):** Tenant prefix isolation, path-traversal rejection, `aws:kms` encryption headers, `<= 300s` signed URL bounds, upload rollback cleanup, RBAC `403` download-url denial, and non-`clean` download-url block in [test_staging_readiness.py](file:///D:/Projects/INHERIT/backend/tests/test_staging_readiness.py).
- **Pending external verification:** Live S3/R2 bucket upload/download smoke test once a staging bucket and IAM credentials are provisioned.
