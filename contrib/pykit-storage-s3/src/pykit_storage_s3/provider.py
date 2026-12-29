"""Optional S3 storage adapter."""

from __future__ import annotations

import importlib
from datetime import UTC, datetime, timedelta
from inspect import isawaitable
from typing import TYPE_CHECKING, Any, BinaryIO, cast

from pykit_errors import AppError, InvalidInputError, NotFoundError
from pykit_errors.codes import ErrorCode
from pykit_storage.base import FileInfo
from pykit_storage.config import StorageConfig
from pykit_storage.limits import LimitedReader, check_size

if TYPE_CHECKING:
    from pykit_storage.registry import StorageRegistry


class S3Storage:
    """S3 object storage backend requiring explicit registration."""

    def __init__(self, config: StorageConfig) -> None:
        if not config.bucket:
            raise InvalidInputError("S3 bucket is required", field="bucket")
        try:
            aioboto3 = importlib.import_module("aioboto3")
        except ImportError as exc:
            msg = "aioboto3 is required for S3Storage; install pykit-storage-s3"
            raise ImportError(msg) from exc

        kwargs: dict[str, str] = {}
        if config.region:
            kwargs["region_name"] = config.region
        if config.access_key_id:
            kwargs["aws_access_key_id"] = config.access_key_id
        if config.secret_access_key:
            kwargs["aws_secret_access_key"] = config.secret_access_key
        self._session = aioboto3.Session(**kwargs)
        self._bucket = config.bucket
        self._endpoint_url = config.endpoint_url
        self._signed_url_max_seconds = config.signed_url_max_seconds
        self._max_file_size = config.max_file_size

    async def upload(self, path: str, data: bytes | BinaryIO) -> None:
        """Upload bytes or a binary stream to S3, up to ``max_file_size``."""
        key = validate_key(path)
        if isinstance(data, bytes):
            check_size(len(data), self._max_file_size)
        async with self._client() as client:
            if isinstance(data, bytes):
                await client.put_object(Bucket=self._bucket, Key=key, Body=data)
            else:
                # An oversized stream fails mid-read and aioboto3 aborts the multipart upload.
                await client.upload_fileobj(LimitedReader(data, self._max_file_size), self._bucket, key)

    async def download(self, path: str) -> bytes:
        """Download an object from S3."""
        key = validate_key(path)
        async with self._client() as client:
            client_error = _client_error_type()
            try:
                response = await client.get_object(Bucket=self._bucket, Key=key)
            except client.exceptions.NoSuchKey as exc:
                raise NotFoundError("file", key) from exc
            except client_error as exc:
                if _client_error_code(exc) in {"404", "NoSuchKey", "NotFound"}:
                    raise NotFoundError("file", key) from exc
                raise AppError(ErrorCode.EXTERNAL_SERVICE, "S3 get_object failed").with_cause(exc) from exc
            body = response["Body"]
            return bytes(await body.read())

    async def delete(self, path: str) -> None:
        """Delete an object from S3."""
        key = validate_key(path)
        async with self._client() as client:
            await client.delete_object(Bucket=self._bucket, Key=key)

    async def exists(self, path: str) -> bool:
        """Return whether an object exists."""
        key = validate_key(path)
        async with self._client() as client:
            client_error = _client_error_type()
            try:
                await client.head_object(Bucket=self._bucket, Key=key)
            except client.exceptions.NoSuchKey:
                return False
            except client_error as exc:
                if _client_error_code(exc) in {"404", "NoSuchKey", "NotFound"}:
                    return False
                raise AppError(ErrorCode.EXTERNAL_SERVICE, "S3 head_object failed").with_cause(exc) from exc
            return True

    async def list(self, prefix: str = "") -> list[FileInfo]:
        """List object metadata under a prefix."""
        safe_prefix = "" if prefix == "" else f"{validate_key(prefix.rstrip('/'))}/"
        items: list[FileInfo] = []
        async with self._client() as client:
            paginator = client.get_paginator("list_objects_v2")
            async for page in paginator.paginate(Bucket=self._bucket, Prefix=safe_prefix):
                for obj in page.get("Contents", []):
                    modified = obj.get("LastModified")
                    items.append(
                        FileInfo(
                            path=str(obj["Key"]),
                            size=int(obj.get("Size", 0)),
                            last_modified=modified
                            if isinstance(modified, datetime)
                            else datetime.now(tz=UTC),
                            content_type="application/octet-stream",
                        )
                    )
        return items

    async def url(self, path: str) -> str:
        """Return an s3:// URL for the object."""
        return f"s3://{self._bucket}/{validate_key(path)}"

    async def signed_url(self, path: str, expiry: timedelta) -> str:
        """Create a bounded presigned GET URL."""
        seconds = int(expiry.total_seconds())
        if seconds <= 0 or seconds > self._signed_url_max_seconds:
            raise InvalidInputError("signed URL expiry is out of bounds", field="expiry")
        async with self._client() as client:
            url = client.generate_presigned_url(
                "get_object",
                Params={"Bucket": self._bucket, "Key": validate_key(path)},
                ExpiresIn=seconds,
            )
            if isawaitable(url):
                url = await url
            return str(url)

    def _client(self) -> Any:
        return self._session.client("s3", endpoint_url=self._endpoint_url)


def validate_key(path: str) -> str:
    """Validate and return a normalized S3 object key."""
    if path == "" or "\x00" in path:
        raise InvalidInputError("storage key must be non-empty and must not contain NUL bytes", field="path")
    if path.startswith("/") or any(part in {"", ".", ".."} for part in path.split("/")):
        raise InvalidInputError("storage key must be a normalized relative path", field="path")
    return path


def _client_error_type() -> type[Exception]:
    return cast("type[Exception]", importlib.import_module("botocore.exceptions").ClientError)


def _client_error_code(exc: BaseException) -> str | None:
    response = getattr(exc, "response", None)
    if not isinstance(response, dict):
        return None
    error = response.get("Error")
    if not isinstance(error, dict):
        return None
    code = error.get("Code")
    return str(code) if code is not None else None


def register(registry: StorageRegistry) -> None:
    """Register the S3 backend in an injected registry."""
    registry.register("s3", S3Storage)
