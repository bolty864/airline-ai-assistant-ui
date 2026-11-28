from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from datetime import date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

import providers
from agents.factory import build_monitoring_agent
from agents.pipeline import get_pipeline
from agents.policy_mapping.documents import chunk_document, extract_lines, parse_filename, select_publishable
from agents.policy_mapping.sources import make_source
from database import get_sessionmaker
from models import KnowledgeEmbedding, KnowledgeVersion, RegulatoryDocument
from repositories.embedding_repository import EmbeddingRepository
from repositories.repository_health_repository import RepositoryHealthRepository
from schemas import IngestRequest
from services.openai_client import get_openai_client
from services.document_types import DocumentParseError
from models.review_request import ReviewRequest
from settings import Settings, get_settings

log = logging.getLogger("aerocomply.self_healing")
_scan_lock = asyncio.Lock()
_EMBED_BATCH_SIZE = 96


class RepositoryHealthService:
    def __init__(self, session: AsyncSession, settings: Settings):
        self.session = session
        self.settings = settings
        self.repository = RepositoryHealthRepository(session)

    async def scan(self) -> dict[str, Any]:
        if _scan_lock.locked():
            return {"scanned": 0, "healthy": 0, "issues_detected": 0, "recovered": 0, "failed": 0,
                    "skipped": True, "statuses": []}
        async with _scan_lock:
            await self._scan_regulatory_documents()
            await self._scan_enterprise_repository()
            await self._scan_published_knowledge()
            await self.session.commit()
            statuses = await self.repository.list_status(limit=1000)
            recovered = sum(item.recovery_status == "RECOVERED" for item in statuses)
            failed = sum(item.recovery_status in {"FAILED", "NOT_RECOVERABLE"} for item in statuses)
            issues = sum(item.issue_type != "NONE" for item in statuses)
            return {
                "scanned": len(statuses),
                "healthy": sum(item.recovery_status == "HEALTHY" for item in statuses),
                "issues_detected": issues,
                "recovered": recovered,
                "failed": failed,
                "skipped": False,
                "statuses": statuses,
            }

    async def status(self, resource_type: str | None = None, limit: int = 200):
        return await self.repository.list_status(resource_type, limit)

    async def recovery_history(self, document_id: int | None = None, limit: int = 100):
        return await self.repository.list_actions(document_id, limit)

    async def restore_document(self, document_id: int) -> dict[str, Any]:
        doc = await self.session.get(RegulatoryDocument, document_id)
        if doc is None:
            from services.self_healing_exceptions import MonitoredDocumentNotFoundError
            raise MonitoredDocumentNotFoundError(f"Document {document_id} is not registered")
        status = await self._refresh_regulatory_document(doc, force_action=True)
        await self.session.commit()
        return {
            "document_id": document_id,
            "issue_type": status.issue_type,
            "detected_at": status.detected_at,
            "recovery_status": status.recovery_status,
            "recovered_at": status.recovered_at,
        }

    async def _record(
        self,
        *,
        resource_key: str,
        resource_type: str,
        resource_id: str | None,
        document_id: int | None = None,
        issue_type: str = "NONE",
        recovery_status: str = "HEALTHY",
        expected_hash: str | None = None,
        actual_hash: str | None = None,
        details: dict[str, Any] | None = None,
        force_action: bool = False,
    ):
        existing = await self.repository.get_status(resource_key)
        now = datetime.utcnow()
        issue_type = issue_type.upper()
        detected_at = now if issue_type != "NONE" else None
        recovered_at = now if recovery_status == "RECOVERED" else None
        status = await self.repository.upsert_status(
            resource_key=resource_key,
            resource_type=resource_type,
            resource_id=resource_id,
            document_id=document_id,
            issue_type=issue_type,
            recovery_status=recovery_status,
            expected_hash=expected_hash,
            actual_hash=actual_hash,
            details=details or {},
            detected_at=detected_at,
            checked_at=now,
            recovered_at=recovered_at,
        )
        new_issue = issue_type != "NONE" and (
            force_action
            or existing is None
            or existing.issue_type != issue_type
            or existing.recovery_status != recovery_status
        )
        if new_issue:
            await self.repository.add_action(
                resource_key=resource_key,
                resource_type=resource_type,
                resource_id=resource_id,
                document_id=document_id,
                issue_type=issue_type,
                recovery_status=recovery_status,
                detected_at=now,
                recovered_at=recovered_at,
                details=details or {},
            )
        return status

    async def _scan_regulatory_documents(self) -> None:
        docs = (await self.session.execute(
            select(RegulatoryDocument).order_by(RegulatoryDocument.id)
        )).scalars().all()
        for doc in docs:
            if doc.status == "HEALING":
                continue
            doc_id, doc_code, expected_hash = doc.id, doc.doc_code, doc.sha256_hash
            try:
                await self._refresh_regulatory_document(doc)
            except Exception:
                log.exception("Regulatory repository check failed", extra={"document_id": doc_id})
                await self.session.rollback()
                await self._record(
                    resource_key=f"regulatory-document:{doc_id}",
                    resource_type="REGULATORY_DOCUMENT",
                    resource_id=doc_code,
                    document_id=doc_id,
                    issue_type="CHECK_FAILED",
                    recovery_status="FAILED",
                    expected_hash=expected_hash,
                    details={"error": "Source validation or storage operation failed"},
                )
        await self.session.flush()

    async def _refresh_regulatory_document(self, doc: RegulatoryDocument, force_action: bool = False):
        doc_id, code = doc.id, doc.doc_code
        original_hash, expected_hash = doc.sha256_hash, doc.sha256_hash
        resource_key = f"regulatory-document:{doc_id}"
        monitor = build_monitoring_agent(self.session, self.settings)
        issue_type = "NONE"
        actual_hash = None
        physically_unhealthy = doc.status != "ACTIVE"
        details: dict[str, Any] = {"source_host": urlparse(doc.source_url).hostname}

        if doc.status == "MISSING":
            issue_type = "MISSING"
        elif doc.status not in {"ACTIVE", "HEALING"}:
            issue_type = "MISSING"
        try:
            state = await monitor.blob.state(doc.blob_path, expected_hash)
            if not state.exists:
                issue_type = "MISSING"
                physically_unhealthy = True
            elif not state.matches(expected_hash):
                physically_unhealthy = True
                issue_type = "MODIFIED"
                try:
                    stored = await monitor.blob.download(doc.blob_path)
                    monitor.parsers.parse(doc.filename, stored)
                except Exception:
                    issue_type = "CORRUPTED"
                actual_hash = state.sha256
        except Exception as exc:
            await self._record(
                resource_key=resource_key,
                resource_type="REGULATORY_DOCUMENT",
                resource_id=code,
                document_id=doc_id,
                issue_type="STORAGE_UNAVAILABLE",
                recovery_status="FAILED",
                expected_hash=expected_hash,
                details={"error": str(exc)[:500]},
                force_action=force_action,
            )
            return await self.repository.get_status(resource_key)

        request = IngestRequest(
            doc_code=code,
            filename=doc.filename,
            regulator=doc.regulator,
            title=doc.title,
            source_url=doc.source_url,
            wait=False,
        )
        try:
            fetched = await monitor.fetcher.fetch(doc.source_url)
            try:
                monitor.parsers.parse(doc.filename, fetched.data)
            except DocumentParseError as exc:
                status = await self._record(
                    resource_key=resource_key,
                    resource_type="REGULATORY_DOCUMENT",
                    resource_id=code,
                    document_id=doc_id,
                    issue_type="CORRUPTED",
                    recovery_status="FAILED",
                    expected_hash=original_hash,
                    actual_hash=hashlib.sha256(fetched.data).hexdigest(),
                    details={**details, "error": str(exc)[:500]},
                    force_action=force_action,
                )
                return status
            result = await monitor.ingest_fetched(request, fetched)
            source_changed = result.sha256_hash != original_hash
            if source_changed:
                issue_type = "MODIFIED"
                details["source_changed"] = True
            recovered = physically_unhealthy or source_changed
            if recovered:
                status = await self._record(
                    resource_key=resource_key,
                    resource_type="REGULATORY_DOCUMENT",
                    resource_id=code,
                    document_id=doc_id,
                    issue_type=issue_type if issue_type != "NONE" else "MISSING",
                    recovery_status="RECOVERED",
                    expected_hash=original_hash,
                    actual_hash=result.sha256_hash,
                    details={**details, "new_version": result.version_tag, "event": result.event},
                    force_action=force_action,
                )
                get_pipeline().schedule(
                    doc_id,
                    force=self.settings.self_heal_force_reextract,
                    reason="agent9_repository_recovery",
                )
                log.warning("Regulatory document recovered", extra={
                    "document_id": doc_id, "issue_type": status.issue_type, "event": result.event,
                })
                return status
            return await self._record(
                resource_key=resource_key,
                resource_type="REGULATORY_DOCUMENT",
                resource_id=code,
                document_id=doc_id,
                expected_hash=result.sha256_hash,
                actual_hash=result.sha256_hash,
                details={"source_host": urlparse(doc.source_url).hostname},
            )
        except Exception as exc:
            await self.session.rollback()
            status = await self._record(
                resource_key=resource_key,
                resource_type="REGULATORY_DOCUMENT",
                resource_id=code,
                document_id=doc_id,
                issue_type=issue_type if issue_type != "NONE" else "SOURCE_UNAVAILABLE",
                recovery_status="FAILED",
                expected_hash=original_hash,
                actual_hash=actual_hash,
                details={**details, "error": (
                    str(exc)[:500] if isinstance(exc, DocumentParseError) else type(exc).__name__
                )},
                force_action=force_action,
            )
            log.error("Regulatory recovery failed", extra={
                "document_id": doc_id, "error_type": type(exc).__name__,
            })
            return status

    async def _scan_enterprise_repository(self) -> None:
        agent3 = providers.agent3_service()
        source = make_source(agent3.settings)
        rows = (await self.session.execute(text(
            "SELECT id, doc_code, blob_path, sha256_hash, status FROM enterprise_documents"
        ))).mappings().all()
        old_active = {row["doc_code"]: row for row in rows if row["status"] == "ACTIVE"}
        try:
            local_root = getattr(source, "root", None)
            if local_root is not None and not Path(local_root).is_dir():
                raise FileNotFoundError(f"Enterprise repository path is unavailable: {local_root}")
            container = getattr(source, "container", None)
            if container is not None and not await asyncio.to_thread(container.exists):
                raise FileNotFoundError("Enterprise repository blob container is unavailable")
            paths = await source.list()
            path_hashes: dict[str, str] = {}
            for path in paths:
                info = parse_filename(path)
                is_register = path.startswith("control_registers/")
                if info or is_register:
                    path_hashes[path] = hashlib.sha256(await source.read(path)).hexdigest()
        except Exception as exc:
            log.exception("Enterprise repository could not be inspected")
            await self._record(
                resource_key="enterprise-repository",
                resource_type="ENTERPRISE_REPOSITORY",
                resource_id=agent3.settings.enterprise_source,
                issue_type="SOURCE_UNAVAILABLE",
                recovery_status="FAILED",
                details={"error": str(exc)[:500]},
            )
            return

        publishable = select_publishable(list(path_hashes))
        current_codes = {item.doc_code for item in publishable}
        current_infos = {item.path: item for item in publishable}
        prior_registers = await self.repository.list_status(resource_type="CONTROL_REGISTER", limit=1000)
        prior_registers_by_key = {item.resource_key: item for item in prior_registers}
        issues: dict[str, tuple[str, str, str | None, dict[str, Any]]] = {}
        needs_reindex = not prior_registers and any(
            path.startswith("control_registers/") for path in path_hashes
        )

        for path, info in current_infos.items():
            current_hash = path_hashes[path]
            row = old_active.get(info.doc_code)
            if row is None:
                needs_reindex = True
                corruption = await self._validate_enterprise_file(source, path)
                issues[path] = (("CORRUPTED" if corruption else "NEW"), None, current_hash,
                                {"doc_code": info.doc_code, "error": corruption})
            elif row["sha256_hash"] != current_hash:
                needs_reindex = True
                corruption = await self._validate_enterprise_file(source, path)
                issues[path] = (("CORRUPTED" if corruption else "MODIFIED"), row["sha256_hash"], current_hash,
                                {"doc_code": info.doc_code, "error": corruption})

        for code, row in old_active.items():
            if code not in current_codes:
                needs_reindex = True
                issues[f"enterprise-document:{code}"] = (
                    "MISSING", row["sha256_hash"], None,
                    {"doc_code": code, "blob_path": row["blob_path"], "note": "The source repository has no recovery URL"},
                )

        register_paths = {path for path in path_hashes if path.startswith("control_registers/")}
        for path in register_paths:
            key = f"enterprise-register:{path}"
            prior = prior_registers_by_key.get(key)
            current_hash = path_hashes[path]
            if prior is None:
                needs_reindex = True
                issues[path] = ("NEW", None, current_hash, {"path": path})
            elif prior.actual_hash != current_hash:
                needs_reindex = True
                issues[path] = ("MODIFIED", prior.actual_hash, current_hash, {"path": path})
        for key, prior in prior_registers_by_key.items():
            path = key.removeprefix("enterprise-register:")
            if path not in register_paths:
                needs_reindex = True
                issues[key] = ("MISSING", prior.expected_hash, None, {
                    "path": path, "note": "The source repository has no recovery URL",
                })

        summary: dict[str, Any] = {}
        ingest_error = None
        if needs_reindex:
            try:
                summary = await agent3.ingest()
            except Exception as exc:
                ingest_error = str(exc)[:500]
                log.exception("Agent 3 repository re-index failed")
        failed_paths = {item.get("path"): item for item in summary.get("failed", [])}

        for path, info in current_infos.items():
            current_hash = path_hashes[path]
            existing_issue = issues.get(path)
            failed_item = failed_paths.get(path)
            affected = existing_issue is not None
            status = "FAILED" if failed_item or (ingest_error and affected) else (
                "RECOVERED" if existing_issue and existing_issue[0] != "NEW" else "HEALTHY"
            )
            issue = (
                existing_issue[0] if existing_issue and existing_issue[0] != "NEW"
                else "REINDEX_FAILED" if failed_item or (ingest_error and affected)
                else "NONE"
            )
            await self._record(
                resource_key=f"enterprise-document:{info.doc_code}",
                resource_type=info.doc_type,
                resource_id=info.doc_code,
                issue_type=issue,
                recovery_status=status,
                expected_hash=existing_issue[1] if existing_issue else current_hash,
                actual_hash=current_hash,
                details={
                    "path": path,
                    "doc_code": info.doc_code,
                    "error": (failed_item or {}).get("error") or ingest_error,
                    "reindexed": bool(needs_reindex and not (failed_item or ingest_error)),
                },
            )

        for key, (issue_type, expected_hash, actual_hash, details) in issues.items():
            if key in current_infos or key in register_paths or issue_type == "NEW":
                continue
            resource_key = key if key.startswith(("enterprise-document:", "enterprise-register:")) \
                else f"enterprise-register:{key}"
            is_missing = issue_type == "MISSING"
            await self._record(
                resource_key=resource_key,
                resource_type="ENTERPRISE_DOCUMENT" if key.startswith("enterprise-document:") else "CONTROL_REGISTER",
                resource_id=details.get("doc_code") or details.get("path"),
                issue_type=issue_type,
                recovery_status=("NOT_RECOVERABLE" if is_missing else
                                 "FAILED" if ingest_error else "RECOVERED"),
                expected_hash=expected_hash,
                actual_hash=actual_hash,
                details={**details, "error": ingest_error, "reindexed": needs_reindex and not ingest_error},
            )

        for path in register_paths:
            current_hash = path_hashes[path]
            previous = prior_registers_by_key.get(f"enterprise-register:{path}")
            issue_info = issues.get(path)
            await self._record(
                resource_key=f"enterprise-register:{path}",
                resource_type="CONTROL_REGISTER",
                resource_id=path,
                issue_type=(issue_info[0] if issue_info and issue_info[0] != "NEW"
                            else "REINDEX_FAILED" if ingest_error else "NONE"),
                recovery_status=("FAILED" if ingest_error else
                                 "RECOVERED" if issue_info and issue_info[0] == "MODIFIED" else "HEALTHY"),
                expected_hash=issue_info[1] if issue_info else (previous.expected_hash if previous else current_hash),
                actual_hash=current_hash,
                details={"path": path, "error": ingest_error, "reindexed": bool(needs_reindex and not ingest_error)},
            )

    @staticmethod
    async def _validate_enterprise_file(source, path: str) -> str | None:
        info = parse_filename(path)
        if info is None:
            return None
        try:
            data = await source.read(path)
            _, chunks = chunk_document(extract_lines(path, data))
            if not chunks:
                return "No readable text chunks were extracted"
        except Exception as exc:
            return f"{type(exc).__name__}: {str(exc)[:300]}"
        return None

    async def _scan_published_knowledge(self) -> None:
        today = date.today()
        versions = (await self.session.execute(
            select(KnowledgeVersion)
            .join(ReviewRequest, ReviewRequest.id == KnowledgeVersion.approved_review_id)
            .where(
                KnowledgeVersion.version_status == "PUBLISHED",
                ReviewRequest.review_status.in_(("APPROVED", "PUBLISHED")),
                KnowledgeVersion.effective_date.is_not(None),
                KnowledgeVersion.effective_date <= today,
                (KnowledgeVersion.expiry_date.is_(None) | (KnowledgeVersion.expiry_date >= today)),
            )
        )).scalars().all()
        if not versions:
            return

        version_ids = [item.id for item in versions]
        indexed = (await self.session.execute(
            select(KnowledgeEmbedding).where(KnowledgeEmbedding.version_id.in_(version_ids))
        )).scalars().all()
        indexed_by_id = {item.version_id: item for item in indexed}
        needs_embedding: list[tuple[KnowledgeVersion, str, str]] = []
        for version in versions:
            content = version.search_text or json.dumps(version.content or {}, sort_keys=True, default=str)
            indexed_row = indexed_by_id.get(version.id)
            issue = "NONE"
            if indexed_row is None or not indexed_row.published or version.embedding is None:
                issue = "EMBEDDING_MISSING"
            elif indexed_row.content != content:
                issue = "EMBEDDING_STALE"
            elif not self._embeddings_match(indexed_row.embedding, version.embedding):
                issue = "EMBEDDING_CORRUPTED"
            if issue != "NONE":
                needs_embedding.append((version, issue, content))

        for offset in range(0, len(needs_embedding), _EMBED_BATCH_SIZE):
            batch = needs_embedding[offset:offset + _EMBED_BATCH_SIZE]
            try:
                response = await get_openai_client().embeddings.create(
                    model=self.settings.azure_openai_embedding_deployment,
                    input=[content or " " for _, _, content in batch],
                )
                data = sorted(response.data, key=lambda item: item.index)
                if len(data) != len(batch):
                    raise RuntimeError("Embedding response count did not match the published knowledge batch")
                for (version, issue, content), embedding in zip(batch, data):
                    version.embedding = embedding.embedding
                    await EmbeddingRepository(self.session).publish_version(version)
                    await self._record(
                        resource_key=f"knowledge-version:{version.id}",
                        resource_type="PUBLISHED_KNOWLEDGE",
                        resource_id=f"{version.entity_type}:{version.entity_id}",
                        issue_type=issue,
                        recovery_status="RECOVERED",
                        expected_hash=None,
                        actual_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(),
                        details={"version_id": version.id, "embedding_rebuilt": True},
                    )
            except Exception as exc:
                log.exception("Published knowledge embedding repair failed")
                for version, issue, content in batch:
                    await self._record(
                        resource_key=f"knowledge-version:{version.id}",
                        resource_type="PUBLISHED_KNOWLEDGE",
                        resource_id=f"{version.entity_type}:{version.entity_id}",
                        issue_type=issue,
                        recovery_status="FAILED",
                        expected_hash=None,
                        actual_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(),
                        details={"version_id": version.id, "error": str(exc)[:500]},
                    )

    @staticmethod
    def _embeddings_match(left, right) -> bool:
        try:
            return len(left) == len(right) and all(
                abs(float(a) - float(b)) <= 1e-6 for a, b in zip(left, right)
            )
        except (TypeError, ValueError):
            return False


async def repository_self_healing_loop() -> None:
    settings = get_settings()
    interval = settings.self_healing_repository_interval_seconds
    log.info("Repository self-healing scheduler started", extra={"interval_seconds": interval})
    while True:
        try:
            async with get_sessionmaker()() as session:
                result = await RepositoryHealthService(session, settings).scan()
                log.info("Repository self-healing scan completed", extra={
                    key: result[key] for key in ("scanned", "healthy", "issues_detected", "recovered", "failed")
                })
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Repository self-healing scan failed")
        await asyncio.sleep(interval)
