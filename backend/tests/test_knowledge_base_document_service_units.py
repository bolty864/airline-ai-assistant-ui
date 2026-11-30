from __future__ import annotations

import asyncio
import hashlib
import io

import pytest
from docx import Document

from agents.policy_mapping.sources import CompositeSource
from services.blob_storage import BlobStorageService
from services.governance_exceptions import GovernanceConflictError
from services.knowledge_base_document_service import KnowledgeBaseDocumentService
from settings import Settings


FILENAME = "CARE Airlines Enterprise Policy Knowledge Base.docx"


def _docx(*paragraphs: str) -> bytes:
    document = Document()
    for paragraph in paragraphs:
        document.add_paragraph(paragraph)
    stream = io.BytesIO()
    document.save(stream)
    return stream.getvalue()


def _docx_without_list_bullet(*paragraphs: str) -> bytes:
    document = Document()
    style = document.styles["List Bullet"]
    document.styles.element.remove(style.element)
    for paragraph in paragraphs:
        document.add_paragraph(paragraph)
    stream = io.BytesIO()
    document.save(stream)
    return stream.getvalue()


def _service(tmp_path):
    settings = Settings(
        local_storage_root=str(tmp_path),
        knowledge_base_blob_container="knowledge-base",
        knowledge_base_document_name=FILENAME,
    )
    return KnowledgeBaseDocumentService(BlobStorageService(settings), settings)


def test_draft_preserves_canonical_until_publish_and_promotes_verified_docx(tmp_path):
    async def scenario():
        service = _service(tmp_path)
        original = _docx("Approved company policy")
        await service.blob.upload(
            service.canonical_blob_path, original, hashlib.sha256(original).hexdigest(),
        )

        reference = await service.create_draft(
            "v1.1",
            {
                "policy_section": "Retain passenger records for the approved period.",
                "action_plan": [{"task": "Update retention schedule", "owner": "Legal", "evidence": "Updated schedule"}],
                "sources": [{"citation": "DGCA CAR, clause 4.2"}],
            },
            "2026-12-01",
        )

        assert reference["draft_blob_path"] == (
            "knowledge-base/policies/drafts/CARE Airlines Enterprise Policy Knowledge Base-draft-v1.1.docx"
        )
        assert await service.download_document() == original
        staged = await service.download_draft(reference)
        backup = await service.replace_with_draft(reference, "v1.0")
        assert backup == original
        archived = await service.blob.download(service.archive_blob_path("v1.0"))
        assert archived == original

        paragraphs = [paragraph.text for paragraph in Document(io.BytesIO(staged)).paragraphs]
        assert "Approved company policy" in paragraphs
        assert "Retain passenger records for the approved period." in paragraphs
        assert any("Update retention schedule" in paragraph for paragraph in paragraphs)
        assert any("DGCA CAR, clause 4.2" in paragraph for paragraph in paragraphs)
        assert await service.download_document() == staged

    asyncio.run(scenario())


def test_draft_refuses_to_replace_a_changed_canonical_document(tmp_path):
    async def scenario():
        service = _service(tmp_path)
        original = _docx("Approved company policy")
        await service.blob.upload(
            service.canonical_blob_path, original, hashlib.sha256(original).hexdigest(),
        )
        reference = await service.create_draft("v1.1", {"policy_section": "Proposed update"}, "2026-12-01")
        changed = _docx("Newer approved company policy")
        await service.blob.upload(
            service.canonical_blob_path, changed, hashlib.sha256(changed).hexdigest(),
        )

        with pytest.raises(GovernanceConflictError, match="older knowledge-base file"):
            await service.replace_with_draft(reference)
        assert await service.download_document() == changed

    asyncio.run(scenario())


def test_draft_renders_without_template_list_bullet_style(tmp_path):
    async def scenario():
        service = _service(tmp_path)
        original = _docx_without_list_bullet("Approved company policy")
        await service.blob.upload(
            service.canonical_blob_path, original, hashlib.sha256(original).hexdigest(),
        )

        reference = await service.create_draft(
            "v1.1",
            {
                "policy_section": "CARE Airlines shall comply with applicable orders.",
                "action_plan": [{"task": "Track compliance", "owner": "Internal Audit", "evidence": "Register"}],
                "sources": [{"citation": "Act, clause 4(1)"}],
            },
            "2026-12-01",
        )

        paragraphs = [
            paragraph.text
            for paragraph in Document(io.BytesIO(await service.download_draft(reference))).paragraphs
        ]
        assert any(paragraph.startswith("- Track compliance") for paragraph in paragraphs)
        assert any(paragraph.startswith("- Act, clause 4(1)") for paragraph in paragraphs)
        assert await service.download_document() == original

    asyncio.run(scenario())


def test_editing_a_staged_draft_keeps_the_canonical_document_unchanged(tmp_path):
    async def scenario():
        service = _service(tmp_path)
        original = _docx("Approved company policy")
        await service.blob.upload(
            service.canonical_blob_path, original, hashlib.sha256(original).hexdigest(),
        )
        reference = await service.create_draft("v1.1", {"policy_section": "Initial proposal"}, "2026-12-01")

        updated = await service.update_draft(
            "v1.1",
            {"policy_section": "Edited proposal with the required safeguard"},
            "2026-12-15",
            reference,
        )

        staged = await service.download_draft(updated)
        paragraphs = [paragraph.text for paragraph in Document(io.BytesIO(staged)).paragraphs]
        assert "Edited proposal with the required safeguard" in paragraphs
        assert "Initial proposal" not in paragraphs
        assert await service.download_document() == original

    asyncio.run(scenario())


def test_composite_source_keeps_blob_and_local_blob_paths_attached_to_their_sources():
    class Source:
        def __init__(self, path, value, location):
            self.path = path
            self.value = value
            self.location = location

        async def list(self):
            return [self.path]

        async def read(self, path):
            assert path == self.path
            return self.value

        def blob_path(self, path):
            assert path == self.path
            return f"{self.location}/{path}"

    async def scenario():
        blob = Source("policies/company.docx", b"blob policy", "knowledge-base")
        local = Source("control_registers/controls.json", b"local controls", "local")
        source = CompositeSource(blob, local)

        assert await source.list() == [blob.path, local.path]
        assert await source.read(blob.path) == b"blob policy"
        assert await source.read(local.path) == b"local controls"
        assert source.blob_path(blob.path) == "knowledge-base/policies/company.docx"
        assert source.blob_path(local.path) == "local/control_registers/controls.json"

    asyncio.run(scenario())


def test_agent3_blob_configuration_combines_policy_and_enterprise_blob_containers(monkeypatch):
    from agents.policy_mapping import config, sources

    class BlobSource:
        def __init__(self, connection_string, container_name, prefix=""):
            self.container_name = container_name
            self.prefix = prefix

    monkeypatch.setattr(sources, "BlobSource", BlobSource)
    monkeypatch.setenv("AZURE_STORAGE_CONNECTION_STRING", "test-connection")
    monkeypatch.setenv("ENTERPRISE_SOURCE", "blob")
    monkeypatch.setenv("ENTERPRISE_BLOB_CONTAINER", "enterprise")
    monkeypatch.setenv("ENTERPRISE_BLOB_PREFIX", "")
    monkeypatch.setenv("BASE_BLOB_CONTAINER", "knowledge-base")

    source = sources.make_source(config.load_settings())

    assert isinstance(source, CompositeSource)
    assert [item.container_name for item in source.sources] == ["knowledge-base", "enterprise"]


def test_blob_paths_route_the_knowledge_base_container_explicitly():
    settings = Settings(knowledge_base_blob_container="knowledge-base")
    blob = BlobStorageService(settings)

    assert blob._split("knowledge-base/policies/company.docx") == (
        "knowledge-base", "policies/company.docx",
    )
    assert blob._split("regulatory-docs/source.pdf") == ("regulatory-docs", "source.pdf")
    assert blob._split("source.pdf") == ("regulatory-docs", "source.pdf")
