"""Upload size limits are enforced before anything is stored."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

import pytest

from pykit_errors import InvalidInputError
from pykit_storage import LocalStorage, StorageComponent, StorageConfig


class _Trickle(BytesIO):
    """Returns one byte per read, like a slow pipe."""

    def read(self, size: int | None = -1) -> bytes:
        return super().read(1)


@pytest.mark.parametrize("data", [b"12345", BytesIO(b"12345"), _Trickle(b"12345")])
async def test_oversized_upload_leaves_existing_object(tmp_path: Path, data: bytes | BytesIO) -> None:
    store = LocalStorage(base_path=str(tmp_path), max_file_size=4)
    await store.upload("f.bin", b"old")

    with pytest.raises(InvalidInputError, match="4 bytes"):
        await store.upload("f.bin", data)

    assert await store.download("f.bin") == b"old"


async def test_uploads_up_to_the_limit(tmp_path: Path) -> None:
    store = LocalStorage(base_path=str(tmp_path), max_file_size=4)

    await store.upload("f.bin", _Trickle(b"1234"))

    assert await store.download("f.bin") == b"1234"


async def test_component_applies_configured_limit(tmp_path: Path) -> None:
    component = StorageComponent(StorageConfig(base_path=str(tmp_path), max_file_size=2))
    await component.start()
    assert component.storage is not None

    with pytest.raises(InvalidInputError):
        await component.storage.upload("f.bin", b"123")


@pytest.mark.parametrize("limit", [0, -1])
def test_limit_must_be_positive(limit: int) -> None:
    with pytest.raises(InvalidInputError):
        StorageConfig(max_file_size=limit)
