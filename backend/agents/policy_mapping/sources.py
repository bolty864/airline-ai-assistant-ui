"""Where the internal enterprise repository lives: local folder or Azure Blob Storage."""
from __future__ import annotations

import asyncio
from pathlib import Path

from .config import Settings


class LocalSource:
    def __init__(self, root: str):
        self.root = Path(root)

    async def list(self) -> list[str]:
        return [p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file()]

    async def read(self, path: str) -> bytes:
        return (self.root / path).read_bytes()

    def blob_path(self, path: str) -> str:
        return f"local://{(self.root / path).as_posix()}"


class BlobSource:
    """Expects the layout: policies/, sops/, control_registers/, audit_procedures/, security_standards/"""

    def __init__(self, connection_string: str, container: str, prefix: str = ""):
        from azure.storage.blob import BlobServiceClient

        self.container = BlobServiceClient.from_connection_string(connection_string).get_container_client(container)
        self.container_name = container
        self.prefix = prefix.strip("/") + "/" if prefix.strip("/") else ""

    async def list(self) -> list[str]:
        def _list():
            return [b.name[len(self.prefix):] for b in self.container.list_blobs(name_starts_with=self.prefix or None)]

        return await asyncio.to_thread(_list)

    async def read(self, path: str) -> bytes:
        return await asyncio.to_thread(lambda: self.container.download_blob(self.prefix + path).readall())

    async def size(self, path: str) -> int:
        return await asyncio.to_thread(
            lambda: self.container.get_blob_client(self.prefix + path).get_blob_properties().size
        )

    def blob_path(self, path: str) -> str:
        return f"{self.container_name}/{self.prefix}{path}"


class CompositeSource:
    def __init__(self, *sources):
        self.sources = sources
        self._owners: dict[str, object] = {}

    async def list(self) -> list[str]:
        self._owners = {}
        for source in self.sources:
            for path in await source.list():
                self._owners.setdefault(path, source)
        return list(self._owners)

    async def read(self, path: str) -> bytes:
        source = self._owners.get(path)
        if source is None:
            raise FileNotFoundError(f"Enterprise source path was not listed: {path}")
        return await source.read(path)

    def blob_path(self, path: str) -> str:
        source = self._owners.get(path)
        if source is None:
            raise FileNotFoundError(f"Enterprise source path was not listed: {path}")
        return source.blob_path(path)


def make_source(s: Settings):
    if s.enterprise_source == "blob":
        if not s.blob_connection_string:
            raise RuntimeError("ENTERPRISE_SOURCE=blob needs AZURE_STORAGE_CONNECTION_STRING")
        enterprise = BlobSource(s.blob_connection_string, s.blob_container, s.blob_prefix)
    else:
        enterprise = LocalSource(s.enterprise_local_path)
    if not s.blob_connection_string:
        return enterprise
    knowledge_base = BlobSource(s.blob_connection_string, s.base_blob_container)
    if (isinstance(enterprise, BlobSource) and s.blob_container == s.base_blob_container
            and not s.blob_prefix.strip("/")):
        return enterprise
    return CompositeSource(knowledge_base, enterprise)
