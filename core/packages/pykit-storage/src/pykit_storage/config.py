"""Storage configuration."""

from __future__ import annotations

from dataclasses import dataclass

from pykit_errors import InvalidInputError
from pykit_storage.limits import DEFAULT_MAX_FILE_SIZE


@dataclass
class StorageConfig:
    """Configuration for the storage component.

    Raises:
        InvalidInputError: If ``max_file_size`` is not positive.
    """

    name: str = "storage"
    provider: str = "local"  # local | s3
    enabled: bool = True
    base_path: str = "./storage"
    max_file_size: int = DEFAULT_MAX_FILE_SIZE  # enforced on upload
    public_url: str = ""
    bucket: str = ""
    region: str | None = None
    endpoint_url: str | None = None
    access_key_id: str | None = None
    secret_access_key: str | None = None
    signed_url_max_seconds: int = 3600

    def __post_init__(self) -> None:
        if self.max_file_size <= 0:
            raise InvalidInputError("max_file_size must be positive", field="max_file_size")
