"""Cross-platform encrypted backup, append-only object replication, manifest, and recovery helpers."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def sha256_file(path: Path) -> str:
    """Compute hex SHA-256 digest using bounded chunk reads."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def find_openssl_binary() -> str:
    """Locate a maintained OpenSSL CLI executable without shell interpolation."""
    for candidate in (
        shutil.which("openssl"),
        r"C:\Program Files\Git\usr\bin\openssl.exe",
        r"C:\Program Files\Git\mingw64\bin\openssl.exe",
    ):
        if candidate and Path(candidate).is_file():
            return str(candidate)
    raise RuntimeError("OpenSSL CLI is required for backup encryption verification.")


def encrypt_file_openssl(src_path: Path, dst_path: Path, passphrase: str) -> None:
    """Encrypt a backup file with OpenSSL AES-256-CBC + PBKDF2 without exposing secrets in argv."""
    if not passphrase or len(passphrase) < 16:
        raise ValueError("Backup passphrase must be at least 16 characters.")
    openssl = find_openssl_binary()
    env = dict(os.environ)
    env["INHERIT_BACKUP_KEY"] = passphrase
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [
            openssl,
            "enc",
            "-aes-256-cbc",
            "-pbkdf2",
            "-iter",
            "200000",
            "-salt",
            "-in",
            str(src_path),
            "-out",
            str(dst_path),
            "-pass",
            "env:INHERIT_BACKUP_KEY",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Backup encryption failed (exit={proc.returncode}).")


def decrypt_file_openssl(src_path: Path, dst_path: Path, passphrase: str) -> None:
    """Decrypt an OpenSSL-encrypted backup artifact without exposing secrets in argv."""
    if not passphrase:
        raise ValueError("Backup passphrase is required for decryption.")
    openssl = find_openssl_binary()
    env = dict(os.environ)
    env["INHERIT_BACKUP_KEY"] = passphrase
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [
            openssl,
            "enc",
            "-d",
            "-aes-256-cbc",
            "-pbkdf2",
            "-iter",
            "200000",
            "-in",
            str(src_path),
            "-out",
            str(dst_path),
            "-pass",
            "env:INHERIT_BACKUP_KEY",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Backup decryption failed (exit={proc.returncode}).")


def replicate_objects_append_only(
    live_root: Path,
    backup_objects_root: Path,
    *,
    fail_after_count: int | None = None,
) -> dict[str, Any]:
    """Replicate objects idempotently without --delete so deleted live files remain recoverable."""
    backup_objects_root.mkdir(parents=True, exist_ok=True)
    copied = 0
    already_present = 0
    inventory: dict[str, dict[str, Any]] = {}

    if not live_root.exists():
        return {"copied": 0, "already_present": 0, "inventory": inventory}

    files = sorted(p for p in live_root.rglob("*") if p.is_file())
    for idx, src_file in enumerate(files, start=1):
        rel = src_file.relative_to(live_root).as_posix()
        src_sha = sha256_file(src_file)
        src_size = src_file.stat().st_size
        dst_file = backup_objects_root / rel
        if dst_file.exists():
            dst_sha = sha256_file(dst_file)
            if dst_sha != src_sha:
                raise RuntimeError(
                    f"Immutable backup conflict for '{rel}': existing digest {dst_sha} != {src_sha}"
                )
            already_present += 1
        else:
            if fail_after_count is not None and idx > fail_after_count:
                raise IOError(f"Simulated interrupted replication before object '{rel}'.")
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_file, dst_file)
            copied += 1
        inventory[rel] = {"sha256": src_sha, "size_bytes": src_size}

    return {
        "copied": copied,
        "already_present": already_present,
        "inventory": inventory,
    }


def backup_sqlite_consistent(live_db: Path, snapshot_db: Path) -> None:
    """Take an online consistent SQLite snapshot using sqlite3.backup."""
    snapshot_db.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(live_db)
    dst = sqlite3.connect(snapshot_db)
    try:
        with dst:
            src.backup(dst)
    finally:
        dst.close()
        src.close()


@dataclass(frozen=True)
class BackupManifest:
    created_at: str
    db_artifact: str
    db_raw_sha256: str
    db_encrypted_sha256: str
    object_count: int
    objects: dict[str, dict[str, Any]]

    def to_json(self) -> str:
        return json.dumps(
            {
                "created_at": self.created_at,
                "db_artifact": self.db_artifact,
                "db_raw_sha256": self.db_raw_sha256,
                "db_encrypted_sha256": self.db_encrypted_sha256,
                "object_count": self.object_count,
                "objects": self.objects,
            },
            indent=2,
            sort_keys=True,
        )


def create_encrypted_backup_bundle(
    *,
    live_db: Path,
    live_storage: Path,
    backup_root: Path,
    passphrase: str,
    fail_after_objects: int | None = None,
) -> tuple[Path, BackupManifest]:
    """Create encrypted DB backup + manifest + append-only object mirror without storing keys."""
    backup_root.mkdir(parents=True, exist_ok=True)
    db_dir = backup_root / "db"
    db_dir.mkdir(parents=True, exist_ok=True)
    obj_dir = backup_root / "objects"

    raw_snapshot = db_dir / "inherit_raw.tmp.db"
    enc_tmp = db_dir / "inherit_pg_equivalent.db.enc.tmp"
    enc_snapshot = db_dir / "inherit_pg_equivalent.db.enc"
    manifest_tmp = db_dir / "manifest.json.tmp"
    manifest_path = db_dir / "manifest.json"
    resolved_backup_root = backup_root.resolve()
    resolved_live_db = live_db.resolve()
    resolved_live_storage = live_storage.resolve()
    if resolved_live_db.is_relative_to(resolved_backup_root):
        raise ValueError("Live database path must not reside inside backup_root.")
    if resolved_live_storage == resolved_backup_root or resolved_live_storage.is_relative_to(
        resolved_backup_root
    ) or resolved_backup_root.is_relative_to(resolved_live_storage):
        raise ValueError("Live storage root and backup_root must be isolated directories.")
    try:
        backup_sqlite_consistent(live_db, raw_snapshot)
        raw_sha = sha256_file(raw_snapshot)
        encrypt_file_openssl(raw_snapshot, enc_tmp, passphrase)
        raw_snapshot.unlink(missing_ok=True)
        enc_sha = sha256_file(enc_tmp)

        rep = replicate_objects_append_only(
            live_storage,
            obj_dir,
            fail_after_count=fail_after_objects,
        )
        manifest = BackupManifest(
            created_at=datetime.now(timezone.utc).isoformat(),
            db_artifact="db/inherit_pg_equivalent.db.enc",
            db_raw_sha256=raw_sha,
            db_encrypted_sha256=enc_sha,
            object_count=len(rep["inventory"]),
            objects=rep["inventory"],
        )
        manifest_tmp.write_text(manifest.to_json(), encoding="utf-8")
        # Commit new encrypted snapshot and manifest atomically ONLY after object replication succeeds.
        enc_tmp.replace(enc_snapshot)
        manifest_tmp.replace(manifest_path)
        return manifest_path, manifest
    except Exception:
        raw_snapshot.unlink(missing_ok=True)
        enc_tmp.unlink(missing_ok=True)
        manifest_tmp.unlink(missing_ok=True)
        raise


def restore_from_backup_bundle(
    *,
    backup_root: Path,
    passphrase: str,
    target_db: Path | None = None,
    target_storage: Path | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Verify manifest structure, checksums, and object sizes before restoring DB/objects."""
    resolved_backup_root = backup_root.resolve()
    manifest_path = backup_root / "db" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for req_key in ("db_artifact", "db_raw_sha256", "db_encrypted_sha256", "object_count", "objects"):
        if req_key not in manifest:
            raise ValueError(f"Backup manifest missing required field '{req_key}'.")
    objects = manifest["objects"]
    if not isinstance(objects, dict) or manifest["object_count"] != len(objects):
        raise ValueError("Backup manifest object_count mismatch.")
    obj_dir = backup_root / "objects"

    restored_db = False
    if target_db is not None:
        resolved_target_db = target_db.resolve()
        if resolved_target_db.is_relative_to(resolved_backup_root):
            raise ValueError("Refusing to restore database inside backup_root.")
        if resolved_target_db.exists() and not overwrite:
            raise FileExistsError(
                f"Refusing to overwrite existing target database '{target_db}' without explicit overwrite=True."
            )
        rel_artifact = str(manifest["db_artifact"] or "").strip()
        if not rel_artifact or Path(rel_artifact).is_absolute() or ".." in Path(rel_artifact).parts:
            raise ValueError("Backup manifest db_artifact path is invalid or unsafe.")
        enc_file = (backup_root / rel_artifact).resolve()
        if not enc_file.is_relative_to(resolved_backup_root) or not enc_file.is_file():
            if not enc_file.is_relative_to(resolved_backup_root):
                raise ValueError("Backup manifest db_artifact path escapes backup_root.")
            raise FileNotFoundError("Encrypted database backup artifact is missing.")
        actual_enc_sha = sha256_file(enc_file)
        if actual_enc_sha != manifest["db_encrypted_sha256"]:
            raise ValueError("Encrypted DB backup checksum mismatch.")
        target_db.parent.mkdir(parents=True, exist_ok=True)
        decrypt_file_openssl(enc_file, target_db, passphrase)
        actual_raw_sha = sha256_file(target_db)
        if actual_raw_sha != manifest["db_raw_sha256"]:
            target_db.unlink(missing_ok=True)
            raise ValueError("Decrypted DB backup checksum mismatch.")
        restored_db = True

    restored_objects = 0
    missing_objects: list[str] = []
    corrupt_objects: list[str] = []
    if target_storage is not None:
        resolved_target = target_storage.resolve()
        if resolved_target.is_relative_to(resolved_backup_root):
            raise ValueError("Refusing to restore storage inside backup_root.")
        resolved_target.mkdir(parents=True, exist_ok=True)
        resolved_obj_dir = obj_dir.resolve()
        for rel, meta in objects.items():
            rel_path = Path(rel)
            if rel_path.is_absolute() or ".." in rel_path.parts:
                raise ValueError(f"Unsafe backup manifest object path '{rel}'.")
            src_obj = (obj_dir / rel).resolve()
            dst_obj = (target_storage / rel).resolve()
            if not src_obj.is_relative_to(resolved_obj_dir) or not dst_obj.is_relative_to(resolved_target):
                raise ValueError(f"Backup object path escapes target directory '{rel}'.")
            if not src_obj.is_file():
                missing_objects.append(rel)
                continue
            if (
                src_obj.stat().st_size != meta["size_bytes"]
                or sha256_file(src_obj) != meta["sha256"]
            ):
                corrupt_objects.append(rel)
                continue
            if dst_obj.exists() and not overwrite:
                raise FileExistsError(
                    f"Refusing to overwrite existing restored object '{dst_obj}' without explicit overwrite=True."
                )
            dst_obj.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_obj, dst_obj)
            restored_objects += 1

    return {
        "restored_db": restored_db,
        "restored_objects": restored_objects,
        "missing_objects": missing_objects,
        "corrupt_objects": corrupt_objects,
    }


def apply_db_backup_retention(db_backups_dir: Path, keep_latest: int = 30) -> list[str]:
    """Delete only old non-empty DB archive snapshots beyond keep_latest while preserving object backups."""
    if keep_latest < 1:
        raise ValueError("keep_latest must be >= 1.")
    archives = sorted(
        (p for p in db_backups_dir.glob("*.enc") if p.is_file() and p.stat().st_size > 0),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    removed: list[str] = []
    for stale in archives[keep_latest:]:
        stale.unlink(missing_ok=True)
        removed.append(stale.name)
    return removed
