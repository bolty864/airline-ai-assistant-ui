from __future__ import annotations

import asyncio
import csv
import io
import logging
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from pypdf import PdfReader
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.engine import make_url

from agents.policy_mapping.config import load_settings as load_enterprise_settings
from agents.policy_mapping.sources import make_source
from models import RegulatoryDocument
from models.data_discovery_scan import DataDiscoveryScan
from repositories.data_discovery_repository import DataDiscoveryRepository
from schemas.data_discovery_schemas import DataDiscoveryScanRequest
from services.blob_storage import BlobStorageService
from services.data_discovery_detector import detect
from services.data_discovery_ai_validator import validate_field
from services.data_discovery_exceptions import DataDiscoveryScanInProgressError
from settings import Settings

log = logging.getLogger("aerocomply.data_discovery")
_scan_lock = asyncio.Lock()
_SCHEMA_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class DataDiscoveryService:
    def __init__(self, session: AsyncSession, settings: Settings):
        self.session = session
        self.settings = settings
        self.repository = DataDiscoveryRepository(session)

    async def scan(self, request: DataDiscoveryScanRequest) -> DataDiscoveryScan:
        if _scan_lock.locked():
            raise DataDiscoveryScanInProgressError("A data discovery scan is already running")
        async with _scan_lock:
            sources = list(dict.fromkeys(request.sources))
            scan = await self.repository.create_scan(sources)
            await self.session.commit()
            scan_id = scan.id
            summary: dict[str, Any] = {
                "findings": 0,
                "source_results": {},
                "errors": [],
                "sample_rows_per_table_or_file": request.sample_rows,
                "pdf_pages_per_document": 200,
                "raw_values_persisted": False,
            }
            status = "COMPLETED"
            for source_type in sources:
                try:
                    if source_type == "POSTGRESQL":
                        result = await self._scan_postgresql(scan_id, request.sample_rows)
                    elif source_type == "FILES":
                        result = await self._scan_file_roots(scan_id, request.sample_rows)
                    else:
                        result = await self._scan_blob_documents(scan_id, request.sample_rows)
                    summary["source_results"][source_type] = result
                    summary["findings"] += result["findings"]
                    summary["errors"].extend(result["errors"])
                    await self.session.commit()
                except Exception as exc:
                    await self.session.rollback()
                    status = "PARTIAL"
                    log.error("Data discovery source scan failed", extra={
                        "scan_id": scan_id, "source_type": source_type, "error_type": type(exc).__name__,
                    })
                    summary["source_results"][source_type] = {
                        "resources_scanned": 0, "findings": 0, "errors": [type(exc).__name__],
                    }
                    summary["errors"].append({"source_type": source_type, "error": type(exc).__name__})
            if summary["errors"] and status == "COMPLETED":
                status = "PARTIAL"
            await self.repository.finish_scan(scan_id, status, summary)
            await self.session.commit()
            result = await self.repository.get_scan(scan_id)
            if result is None:
                raise RuntimeError(f"Data discovery scan {scan_id} was not persisted")
            return result

    async def reports(self, limit: int):
        return await self.repository.reports(limit)

    async def findings(self, scan_id: int | None, source: str | None, classification: str | None,
                       risk: str | None, limit: int):
        return await self.repository.findings(
            scan_id=scan_id, source=source, classification=classification, risk=risk, limit=limit,
        )

    async def dashboard(self):
        return await self.repository.dashboard()

    async def _scan_postgresql(self, scan_id: int, sample_rows: int) -> dict[str, Any]:
        schemas = [item.strip() for item in self.settings.data_discovery_postgres_schemas.split(",") if item.strip()]
        if not schemas or any(not _SCHEMA_NAME.fullmatch(item) for item in schemas):
            raise ValueError("DATA_DISCOVERY_POSTGRES_SCHEMAS contains an invalid schema name")
        columns = (await self.session.execute(text(
            """
            SELECT c.table_schema, c.table_name, c.column_name
            FROM information_schema.columns c
            JOIN information_schema.tables t
              ON t.table_schema = c.table_schema AND t.table_name = c.table_name
            WHERE c.table_schema = ANY(CAST(:schemas AS TEXT[]))
              AND t.table_type = 'BASE TABLE'
              AND c.data_type <> 'bytea'
            ORDER BY c.table_schema, c.table_name, c.ordinal_position
            """
        ), {"schemas": schemas})).mappings().all()
        grouped: dict[tuple[str, str], list[str]] = defaultdict(list)
        for column in columns:
            grouped[(column["table_schema"], column["table_name"])].append(column["column_name"])

        source_name = self.settings.data_discovery_database_name or (
            make_url(self.settings.database_url).database or "configured-postgresql"
        )
        preparer = self.session.get_bind().dialect.identifier_preparer
        found = 0
        resources = 0
        errors: list[dict[str, str]] = []
        for (schema_name, table_name), names in grouped.items():
            try:
                async with self.session.begin_nested():
                    table_sql = f"{preparer.quote(schema_name)}.{preparer.quote(table_name)}"
                    selected_columns = ", ".join(
                        f"LEFT(CAST({preparer.quote(name)} AS TEXT), 10000) AS {preparer.quote(name)}"
                        for name in names
                    )
                    rows = (await self.session.execute(
                        text(f"SELECT {selected_columns} FROM {table_sql} LIMIT :row_limit"),
                        {"row_limit": sample_rows},
                    )).mappings().all()
                    values: dict[str, list[Any]] = {name: [] for name in names}
                    for row in rows:
                        for name in names:
                            values[name].append(row[name])
                    for name, items in values.items():
                        found += await self._save_column(
                            scan_id, "POSTGRESQL", source_name, f"{schema_name}.{table_name}", name, items,
                        )
                resources += 1
            except Exception as exc:
                errors.append({"location": f"{schema_name}.{table_name}", "error": type(exc).__name__})
                log.warning("PostgreSQL table scan failed", extra={
                    "scan_id": scan_id, "location": f"{schema_name}.{table_name}",
                    "error_type": type(exc).__name__,
                })
        return {"resources_scanned": resources, "findings": found, "errors": errors}

    async def _scan_file_roots(self, scan_id: int, sample_rows: int) -> dict[str, Any]:
        roots = [Path(item.strip()).resolve() for item in self.settings.data_discovery_file_roots.split(",")
                 if item.strip()]
        enterprise_settings = load_enterprise_settings()
        if enterprise_settings.enterprise_source == "local":
            roots.append(Path(enterprise_settings.enterprise_local_path).resolve())
        roots = list(dict.fromkeys(roots))
        if not roots:
            return {"resources_scanned": 0, "findings": 0, "errors": [], "skipped": "No file roots configured"}
        resources = 0
        findings = 0
        errors: list[dict[str, str]] = []
        max_files = self.settings.data_discovery_max_files
        for root in roots:
            if not root.is_dir():
                errors.append({"location": str(root), "error": "ROOT_UNAVAILABLE"})
                continue
            for path in root.rglob("*"):
                if resources >= max_files:
                    errors.append({"location": str(root), "error": "FILE_LIMIT_REACHED"})
                    break
                if path.is_symlink() or not path.is_file() or path.suffix.casefold() not in {".csv", ".xlsx", ".pdf"}:
                    continue
                try:
                    resolved = path.resolve()
                    if root not in resolved.parents or path.stat().st_size > self.settings.data_discovery_max_file_bytes:
                        errors.append({"location": str(path.relative_to(root)), "error": "FILE_LIMIT_OR_PATH"})
                        continue
                    content = await asyncio.to_thread(
                        self._read_bounded_file, path, self.settings.data_discovery_max_file_bytes,
                    )
                    columns = self._extract_file_columns(path.name, content, sample_rows)
                    relative = str(path.relative_to(root))
                    for column_name, values in columns.items():
                        findings += await self._save_column(
                            scan_id, "FILES", relative, relative, column_name, values,
                        )
                    resources += 1
                except Exception as exc:
                    errors.append({"location": str(path.relative_to(root)), "error": type(exc).__name__})
                    log.warning("File scan failed", extra={
                        "scan_id": scan_id, "location": str(path.relative_to(root)),
                        "error_type": type(exc).__name__,
                    })
        return {"resources_scanned": resources, "findings": findings, "errors": errors}

    async def _scan_blob_documents(self, scan_id: int, sample_rows: int) -> dict[str, Any]:
        resources = 0
        findings = 0
        errors: list[dict[str, str]] = []
        enterprise_settings = load_enterprise_settings()
        if enterprise_settings.enterprise_source == "blob":
            try:
                enterprise_source = make_source(enterprise_settings)
                paths = await enterprise_source.list()
                for path in paths[:self.settings.data_discovery_max_files]:
                    if Path(path).suffix.casefold() not in {".csv", ".xlsx", ".pdf"}:
                        continue
                    try:
                        size = await enterprise_source.size(path)
                        if size > self.settings.data_discovery_max_file_bytes:
                            errors.append({"location": path, "error": "FILE_SIZE_LIMIT"})
                            continue
                        content = await enterprise_source.read(path)
                        columns = self._extract_file_columns(path, content, sample_rows)
                        location = f"{enterprise_settings.blob_container}/{path}"
                        for column_name, values in columns.items():
                            findings += await self._save_column(
                                scan_id, "BLOB", enterprise_settings.blob_container, location, column_name, values,
                            )
                        resources += 1
                    except Exception as exc:
                        errors.append({"location": path, "error": type(exc).__name__})
                        log.warning("Enterprise blob scan failed", extra={
                            "scan_id": scan_id, "error_type": type(exc).__name__,
                        })
            except Exception as exc:
                errors.append({"location": "enterprise-blob-source", "error": type(exc).__name__})
                log.warning("Enterprise blob source unavailable", extra={
                    "scan_id": scan_id, "error_type": type(exc).__name__,
                })
        documents = (await self.session.execute(
            select(RegulatoryDocument.id, RegulatoryDocument.filename, RegulatoryDocument.blob_path)
        )).all()
        if documents:
            storage = BlobStorageService(self.settings)
            for document_id, filename, blob_path in documents:
                if Path(filename).suffix.casefold() not in {".csv", ".xlsx", ".pdf"}:
                    continue
                try:
                    if blob_path.startswith(("http://", "https://")):
                        raise ValueError("External blob URLs are not scanned")
                    content = await storage.download(
                        blob_path, max_bytes=self.settings.data_discovery_max_file_bytes,
                    )
                    columns = self._extract_file_columns(filename, content, sample_rows)
                    location = f"document:{document_id}/{blob_path}"
                    for column_name, values in columns.items():
                        findings += await self._save_column(
                            scan_id, "BLOB", self.settings.regulatory_blob_container, location, column_name, values,
                        )
                    resources += 1
                except Exception as exc:
                    errors.append({"location": f"document:{document_id}", "error": type(exc).__name__})
                    log.warning("Blob document scan failed", extra={
                        "scan_id": scan_id, "document_id": document_id, "error_type": type(exc).__name__,
                    })
        return {"resources_scanned": resources, "findings": findings, "errors": errors}

    def _extract_file_columns(self, filename: str, content: bytes, sample_rows: int) -> dict[str, list[Any]]:
        extension = Path(filename).suffix.casefold()
        if extension == ".csv":
            reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig", errors="replace")))
            columns: dict[str, list[Any]] = {
                str(name or ""): [] for name in (reader.fieldnames or [])[:1000]
            }
            for row_number, row in enumerate(reader):
                if row_number >= sample_rows:
                    break
                for name in columns:
                    columns[name].append(row.get(name))
            return columns
        if extension == ".xlsx":
            from openpyxl import load_workbook

            workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
            output: dict[str, list[Any]] = {}
            try:
                for worksheet in workbook.worksheets[:100]:
                    iterator = worksheet.iter_rows(max_row=sample_rows + 1, max_col=1000, values_only=True)
                    headers = next(iterator, ())
                    columns = {str(value or f"column_{index + 1}"): [] for index, value in enumerate(headers)}
                    for row_number, row in enumerate(iterator):
                        if row_number >= sample_rows:
                            break
                        for index, name in enumerate(columns):
                            columns[name].append(row[index] if index < len(row) else None)
                    output.update({f"{worksheet.title}.{name}": values for name, values in columns.items()})
            finally:
                workbook.close()
            return output
        if extension == ".pdf":
            reader = PdfReader(io.BytesIO(content), strict=False)
            text_values = [(page.extract_text() or "")[:10000] for page in reader.pages[:200]]
            return {"document_text": text_values}
        raise ValueError("Unsupported discovery file format")

    @staticmethod
    def _read_bounded_file(path: Path, max_bytes: int) -> bytes:
        with path.open("rb") as file:
            data = file.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise ValueError("File exceeds the configured discovery size limit")
        return data

    async def _save_column(
        self,
        scan_id: int,
        source_type: str,
        source: str,
        location: str,
        column_name: str,
        values: list[Any],
    ) -> int:
        detections = detect(column_name, values)
        if not detections:
            return 0
        ai_validation = None
        if self.settings.data_discovery_ai_validation_enabled:
            try:
                ai_validation = await validate_field(
                    self.settings, source_type, column_name, [item.data_type for item in detections],
                )
            except Exception as exc:
                log.warning("Optional AI field validation failed", extra={
                    "scan_id": scan_id, "source_type": source_type, "error_type": type(exc).__name__,
                })
        for detection in detections:
            await self.repository.add_finding(scan_id, {
                "source_type": source_type,
                "source": source,
                "location": location,
                "column_name": column_name,
                "data_type": detection.data_type,
                "classification": detection.classification,
                "risk": detection.risk,
                "risk_score": detection.risk_score,
                "match_count": detection.match_count,
                "confidence": detection.confidence,
                "details": {
                    "sampled_values": detection.sampled_values,
                    **({"ai_validation": ai_validation} if ai_validation else {}),
                },
            })
        return len(detections)
