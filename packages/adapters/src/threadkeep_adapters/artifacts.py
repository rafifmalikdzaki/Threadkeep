"""Content-addressed artifact storage (local filesystem default + optional S3)."""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import tempfile
import time
from pathlib import Path
from urllib.parse import urlencode

from threadkeep_core.ids import sha256_hex


def _safe_segment(value: str) -> str:
    if not value or "/" in value or "\\" in value or ".." in value:
        raise ValueError(f"Unsafe path segment: {value!r}")
    return value


class LocalArtifactStore:
    """Tenant-scoped local filesystem artifact store with SHA-256 digests and signed URLs."""

    def __init__(self, root_dir: Path, signing_secret: str) -> None:
        self._root = root_dir
        self._secret = signing_secret.encode("utf-8")
        self._root.mkdir(parents=True, exist_ok=True)

    def _artifact_path(self, tenant_id: str, artifact_id: str) -> Path:
        t = _safe_segment(tenant_id)
        a = _safe_segment(artifact_id)
        return self._root / t / a

    async def put_bytes(
        self,
        *,
        tenant_id: str,
        artifact_id: str,
        content: bytes,
        content_type: str = "application/json",
    ) -> str:
        _ = content_type
        path = self._artifact_path(tenant_id, artifact_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Readers should observe either a complete immutable file or no file at all.
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
            staging = Path(temp.name)
            try:
                temp.write(content)
                temp.flush()
                os.fsync(temp.fileno())
                os.link(staging, path)
            except FileExistsError:
                if path.read_bytes() != content:
                    raise ValueError("Artifact IDs cannot be reused for changed content.") from None
            finally:
                staging.unlink(missing_ok=True)
        return f"sha256:{sha256_hex(content)}"

    async def get_bytes(self, *, tenant_id: str, artifact_id: str) -> bytes:
        path = self._artifact_path(tenant_id, artifact_id)
        if not path.is_file():
            raise FileNotFoundError(f"Artifact not found: {tenant_id}/{artifact_id}")
        content = path.read_bytes()
        digest = re.fullmatch(r"(?:comparison|draft)_job_[0-9a-f]{32}_([0-9a-f]{64})", artifact_id)
        if digest and sha256_hex(content) != digest[1]:
            raise ValueError("Stored evidence no longer matches its digest.")
        return content

    def sign_access_url(
        self,
        *,
        tenant_id: str,
        artifact_id: str,
        expires_in_seconds: int = 300,
    ) -> str:
        expires_at = int(time.time()) + expires_in_seconds
        msg = f"{tenant_id}:{artifact_id}:{expires_at}".encode()
        sig = hmac.new(self._secret, msg, hashlib.sha256).hexdigest()
        query = urlencode({"expires": expires_at, "sig": sig})
        return f"/v1/artifacts/{artifact_id}?{query}"

    def verify_signature(
        self,
        *,
        tenant_id: str,
        artifact_id: str,
        expires: int,
        sig: str,
    ) -> bool:
        if expires < int(time.time()):
            return False
        msg = f"{tenant_id}:{artifact_id}:{expires}".encode()
        expected = hmac.new(self._secret, msg, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, sig)


class S3ArtifactStore:
    """Optional S3-compatible artifact store (loaded lazily to keep control plane light)."""

    def __init__(self, *, bucket: str, endpoint_url: str | None = None) -> None:
        import boto3

        self._bucket = bucket
        self._client = boto3.client("s3", endpoint_url=endpoint_url or None)

    def _key(self, tenant_id: str, artifact_id: str) -> str:
        return f"{_safe_segment(tenant_id)}/{_safe_segment(artifact_id)}"

    async def put_bytes(
        self,
        *,
        tenant_id: str,
        artifact_id: str,
        content: bytes,
        content_type: str = "application/json",
    ) -> str:
        digest = f"sha256:{sha256_hex(content)}"
        self._client.put_object(
            Bucket=self._bucket,
            Key=self._key(tenant_id, artifact_id),
            Body=content,
            ContentType=content_type,
            Metadata={"sha256": digest},
        )
        return digest

    async def get_bytes(self, *, tenant_id: str, artifact_id: str) -> bytes:
        resp = self._client.get_object(Bucket=self._bucket, Key=self._key(tenant_id, artifact_id))
        body: bytes = resp["Body"].read()
        return body

    def sign_access_url(
        self,
        *,
        tenant_id: str,
        artifact_id: str,
        expires_in_seconds: int = 300,
    ) -> str:
        url: str = self._client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self._bucket, "Key": self._key(tenant_id, artifact_id)},
            ExpiresIn=expires_in_seconds,
        )
        return url
