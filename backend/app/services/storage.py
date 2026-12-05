"""
Storage service for Cloudflare R2.
Includes mock mode for development without R2 credentials.
"""

import hashlib
import hmac
import logging
import secrets
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from app.core.config import get_settings

logger = logging.getLogger(__name__)


def resolve_r2_endpoint(account_id: str, override: str = "") -> str:
    explicit = (override or "").strip()
    if explicit:
        return explicit
    return f"https://{account_id}.eu.r2.cloudflarestorage.com"


settings = get_settings()

MOCK_STORAGE_DIR = Path(__file__).parent.parent.parent / "mock_storage"

# Maximum file size (10MB)
MAX_FILE_SIZE = 10 * 1024 * 1024


class StoredObjectTooLarge(Exception):
    """Object is over MAX_FILE_SIZE. The body was not downloaded."""

    def __init__(self, size: int):
        self.size = int(size)
        super().__init__(self.size)


def file_exceeds_cap(size: int) -> bool:
    return size > MAX_FILE_SIZE


def file_too_large_detail() -> str:
    return f"File size exceeds maximum allowed size of {MAX_FILE_SIZE // (1024 * 1024)}MB"


_MOCK_URL_SECRET = (get_settings().mock_url_secret or secrets.token_hex(32)).encode()

# 10 MB at 300 kbit/s takes about 4.7 minutes. Five minutes is the shortest
# round window that still finishes that upload, with a little room for a stall.
PRESIGN_PUT_SECONDS = 300


def _mock_signature(storage_key: str, expires: int) -> str:
    message = f"{storage_key}:{expires}".encode()
    return hmac.new(_MOCK_URL_SECRET, message, hashlib.sha256).hexdigest()


def sign_mock_url(prefix: str, storage_key: str, expires_in: int) -> str:
    """Mock-mode stand-in for an R2 presigned URL: valid for one key, until it expires."""
    expires = int(time.time()) + expires_in
    return f"{prefix}{storage_key}?expires={expires}&signature={_mock_signature(storage_key, expires)}"


def verify_mock_signature(storage_key: str, expires: int, signature: str) -> bool:
    if expires < time.time():
        return False
    return hmac.compare_digest(_mock_signature(storage_key, expires), signature)


def user_storage_prefix(clerk_id: str) -> str:
    """Folder prefix for one Clerk user. Rejects anything that could escape it."""
    if (
        not isinstance(clerk_id, str)
        or not clerk_id
        or clerk_id != clerk_id.strip()
        or "/" in clerk_id
        or "\\" in clerk_id
        or ".." in clerk_id
        or clerk_id.startswith(".")
    ):
        raise ValueError("unsafe storage prefix")
    return f"{clerk_id}/"


def _validate_storage_key(storage_key: str, base_dir: Path) -> Path:
    """
    Validate storage key to prevent path traversal attacks.
    Returns the resolved file path if valid.
    Raises ValueError if the path would escape the base directory.
    """
    # Reject obviously malicious patterns
    if any(part.startswith("..") for part in Path(storage_key).parts) or storage_key.startswith("/"):
        raise ValueError("Invalid storage key: path traversal attempt detected")
    
    # Resolve the full path and ensure it's within base_dir
    file_path = (base_dir / storage_key).resolve()
    base_resolved = base_dir.resolve()
    
    # Check that resolved path starts with the base directory
    try:
        file_path.relative_to(base_resolved)
    except ValueError:
        raise ValueError("Invalid storage key: path traversal attempt detected")
    
    return file_path


class StorageService:
    """
    Handles file storage operations.
    Uses Cloudflare R2 in production, local filesystem in mock mode.
    """

    def __init__(self):
        self.mock_mode = settings.storage_mock_mode
        self.s3_client = None
        self.bucket_name = None

        if not self.mock_mode:
            # No silent fallback: in production, local files would be lost on redeploy.
            import boto3
            from botocore.config import Config

            self.s3_client = boto3.client(
                "s3",
                endpoint_url=resolve_r2_endpoint(settings.r2_account_id, settings.r2_endpoint_url),
                aws_access_key_id=settings.r2_access_key_id,
                aws_secret_access_key=settings.r2_secret_access_key,
                config=Config(signature_version="s3v4"),
                region_name="auto",
            )
            self.bucket_name = settings.r2_bucket_name

        if self.mock_mode:
            MOCK_STORAGE_DIR.mkdir(parents=True, exist_ok=True)

    def generate_storage_key(self, user_id: str, filename: str) -> str:
        timestamp = datetime.utcnow().strftime("%Y/%m")
        unique_id = uuid.uuid4().hex[:8]
        safe_filename = "".join(c if c.isalnum() or c in ".-_" else "_" for c in filename)
        return f"{user_id}/{timestamp}/{unique_id}_{safe_filename}"

    def get_upload_url(
        self,
        storage_key: str,
        content_type: str,
        expires_in: int = PRESIGN_PUT_SECONDS,
        *,
        content_length: Optional[int] = None,
    ) -> str:
        if self.mock_mode:
            # Relative URL so the Next.js rewrite (or same-origin API) can proxy it.
            return sign_mock_url("/api/files/mock-upload/", storage_key, expires_in)

        if content_length is None or content_length < 1 or file_exceeds_cap(content_length):
            raise ValueError("content length is required and must be within the upload cap")

        # R2 has no presigned POST, so it cannot apply content-length-range.
        # ContentLength is signed; any other Content-Length fails the signature.
        url = self.s3_client.generate_presigned_url(
            "put_object",
            Params={
                "Bucket": self.bucket_name,
                "Key": storage_key,
                "ContentType": content_type,
                "ContentLength": int(content_length),
            },
            ExpiresIn=expires_in,
        )
        return url

    def get_download_url(self, storage_key: str, expires_in: int = 3600) -> str:
        if self.mock_mode:
            return sign_mock_url("/api/files/", storage_key, expires_in)

        url = self.s3_client.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": self.bucket_name,
                "Key": storage_key,
            },
            ExpiresIn=expires_in,
        )
        return url

    def save_file_mock(self, storage_key: str, content: bytes) -> str:
        if not self.mock_mode:
            raise RuntimeError("save_file_mock called in non-mock mode")

        file_path = _validate_storage_key(storage_key, MOCK_STORAGE_DIR)
        if file_path.exists():
            # Originals are write-once, like R2 with object lock.
            raise FileExistsError(f"{storage_key} already exists")
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_bytes(content)
        return str(file_path)

    def replace_file(self, storage_key: str, content: bytes) -> None:
        """Overwrite an object that was just uploaded. Used to store a re-encoded image."""
        if self.mock_mode:
            file_path = _validate_storage_key(storage_key, MOCK_STORAGE_DIR)
            file_path.parent.mkdir(parents=True, exist_ok=True)
            file_path.write_bytes(content)
            return
        if not self.s3_client:
            return
        self.s3_client.put_object(Bucket=self.bucket_name, Key=storage_key, Body=content)

    def content_length(self, storage_key: str) -> Optional[int]:
        """Size from HEAD or stat. None if the object is missing. Does not download it."""
        if self.mock_mode:
            try:
                file_path = _validate_storage_key(storage_key, MOCK_STORAGE_DIR)
            except ValueError:
                return None
            if not file_path.is_file():
                return None
            return file_path.stat().st_size

        if not self.s3_client:
            return None
        from botocore.exceptions import ClientError

        try:
            head = self.s3_client.head_object(Bucket=self.bucket_name, Key=storage_key)
        except ClientError as exc:
            code = str((exc.response or {}).get("Error", {}).get("Code", ""))
            if code in {"404", "NoSuchKey", "NotFound"}:
                return None
            raise
        length = head.get("ContentLength")
        if length is None:
            return None
        return int(length)

    def get_file(self, storage_key: str) -> Optional[bytes]:
        try:
            size = self.content_length(storage_key)
        except Exception:
            logger.exception("Could not read the size of %s", storage_key)
            return None
        if size is None:
            return None
        if file_exceeds_cap(size):
            raise StoredObjectTooLarge(size)
        try:
            if self.mock_mode:
                return self._read_mock_capped(storage_key)
            return self._read_object_capped(storage_key)
        except StoredObjectTooLarge:
            raise
        except Exception:
            logger.exception("Could not read %s", storage_key)
            return None

    def _read_mock_capped(self, storage_key: str) -> Optional[bytes]:
        file_path = _validate_storage_key(storage_key, MOCK_STORAGE_DIR)
        if not file_path.is_file():
            return None
        size = file_path.stat().st_size
        if file_exceeds_cap(size):
            raise StoredObjectTooLarge(size)
        with file_path.open("rb") as handle:
            data = handle.read(MAX_FILE_SIZE + 1)
        if len(data) > MAX_FILE_SIZE:
            raise StoredObjectTooLarge(len(data))
        return data

    def _read_object_capped(self, storage_key: str) -> bytes:
        # Inclusive range end, so the response is at most one byte over the cap.
        obj = self.s3_client.get_object(
            Bucket=self.bucket_name,
            Key=storage_key,
            Range=f"bytes=0-{MAX_FILE_SIZE}",
        )
        body = obj["Body"]
        try:
            data = body.read(MAX_FILE_SIZE + 1)
        finally:
            close = getattr(body, "close", None)
            if callable(close):
                close()
        if not isinstance(data, (bytes, bytearray)):
            data = bytes(data)
        else:
            data = bytes(data)
        if len(data) > MAX_FILE_SIZE + 1:
            data = data[: MAX_FILE_SIZE + 1]
        if len(data) > MAX_FILE_SIZE:
            raise StoredObjectTooLarge(len(data))
        return data

    def copy_object(self, storage_key: str, dest) -> bool:
        """Stream the object into dest in chunks. No size cap. False if it is missing."""
        if self.mock_mode:
            try:
                file_path = _validate_storage_key(storage_key, MOCK_STORAGE_DIR)
            except ValueError:
                return False
            if not file_path.is_file():
                return False
            with file_path.open("rb") as source:
                _copy_chunks(source, dest)
            return True
        if not self.s3_client:
            return False
        from botocore.exceptions import ClientError

        try:
            obj = self.s3_client.get_object(Bucket=self.bucket_name, Key=storage_key)
        except ClientError as exc:
            code = str((exc.response or {}).get("Error", {}).get("Code", ""))
            if code in {"404", "NoSuchKey", "NotFound"}:
                return False
            raise
        body = obj["Body"]
        try:
            _copy_chunks(body, dest)
        finally:
            close = getattr(body, "close", None)
            if callable(close):
                close()
        return True

    def get_file_mock(self, storage_key: str) -> Optional[bytes]:
        """Get file from local filesystem in mock mode."""
        if not self.mock_mode:
            raise RuntimeError("get_file_mock called in non-mock mode")

        try:
            return self._read_mock_capped(storage_key)
        except StoredObjectTooLarge:
            raise
        except (ValueError, OSError):
            return None

    def get_file_path_mock(self, storage_key: str) -> Optional[Path]:
        if not self.mock_mode:
            return None

        try:
            file_path = _validate_storage_key(storage_key, MOCK_STORAGE_DIR)
            if file_path.exists():
                return file_path
        except ValueError:
            return None
        return None

    def list_prefix(self, prefix: str) -> list[str]:
        """Object keys under prefix. prefix must be `{clerk_id}/`."""
        prefix = user_storage_prefix(prefix[:-1] if prefix.endswith("/") else prefix)
        if self.mock_mode:
            root = MOCK_STORAGE_DIR.resolve()
            folder = _validate_storage_key(prefix, MOCK_STORAGE_DIR)
            if not folder.is_dir():
                return []
            keys: list[str] = []
            try:
                paths = list(folder.rglob("*"))
            except OSError:
                raise
            for path in paths:
                try:
                    if not path.is_file():
                        continue
                    key = path.resolve().relative_to(root).as_posix()
                except OSError:
                    continue
                if key.startswith(prefix):
                    keys.append(key)
            return keys

        if not self.s3_client:
            return []
        keys = []
        token = None
        while True:
            kwargs = {"Bucket": self.bucket_name, "Prefix": prefix}
            if token:
                kwargs["ContinuationToken"] = token
            response = self.s3_client.list_objects_v2(**kwargs)
            for obj in response.get("Contents") or []:
                key = obj.get("Key") or ""
                if key.startswith(prefix) and ".." not in key.split("/"):
                    keys.append(key)
            if not response.get("IsTruncated"):
                break
            token = response.get("NextContinuationToken")
            if not token:
                break
        return keys

    def delete_prefix(self, prefix: str) -> list[str]:
        """Delete every object under prefix. Returns keys that are still there."""
        prefix = user_storage_prefix(prefix[:-1] if prefix.endswith("/") else prefix)
        failed: list[str] = []
        for key in self.list_prefix(prefix):
            if not key.startswith(prefix) or ".." in key.split("/"):
                failed.append(key)
                continue
            if not self.delete_file(key) and self.file_exists(key):
                failed.append(key)
        if self.mock_mode and not failed:
            folder = _validate_storage_key(prefix, MOCK_STORAGE_DIR)
            if folder.is_dir():
                for path in sorted(folder.rglob("*"), reverse=True):
                    if path.is_dir():
                        try:
                            path.rmdir()
                        except OSError:
                            pass
                try:
                    folder.rmdir()
                except OSError:
                    pass
        return failed

    def delete_file(self, storage_key: str) -> bool:
        if self.mock_mode:
            try:
                file_path = _validate_storage_key(storage_key, MOCK_STORAGE_DIR)
                if file_path.exists():
                    file_path.unlink()
                    return True
            except ValueError:
                return False
            return False

        try:
            self.s3_client.delete_object(Bucket=self.bucket_name, Key=storage_key)
            return True
        except Exception:
            return False

    def file_exists(self, storage_key: str) -> bool:
        if self.mock_mode:
            try:
                file_path = _validate_storage_key(storage_key, MOCK_STORAGE_DIR)
                return file_path.exists()
            except ValueError:
                return False

        from botocore.exceptions import ClientError

        try:
            self.s3_client.head_object(Bucket=self.bucket_name, Key=storage_key)
            return True
        except ClientError as exc:
            code = str((exc.response or {}).get("Error", {}).get("Code", ""))
            if code in {"404", "NoSuchKey", "NotFound"}:
                return False
            raise


def _copy_chunks(source, dest, chunk_size: int = 64 * 1024) -> None:
    while True:
        chunk = source.read(chunk_size)
        if not chunk:
            break
        dest.write(chunk)


_storage_service: Optional[StorageService] = None


def get_storage_service() -> StorageService:
    global _storage_service
    if _storage_service is None:
        _storage_service = StorageService()
    return _storage_service
