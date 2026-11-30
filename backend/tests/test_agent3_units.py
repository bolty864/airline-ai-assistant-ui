"""Agent 3 unit tests (no DB, no LLM)."""
from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace


from agents.policy_mapping.documents import chunk_document, parse_filename, select_publishable
from agents.policy_mapping.mapper import PolicyControlMappingAgent
from agents.policy_mapping.retriever import build_tsquery, rrf_fuse
from agents.policy_mapping.service import Agent3Service

ROOT = Path(__file__).resolve().parents[1]


# ----------------------------------------------------------------- unit tests

def test_filename_versioning_skips_drafts():
    picked = select_publishable([
        "policies/Passenger_Data_Policy_v1_APPROVED.md",
        "policies/Passenger_Data_Policy_v2_DRAFT.md",
        "policies/Cyber_Security_Policy_v1.2_APPROVED.md",
        "policies/Cyber_Security_Policy_v1.10_APPROVED.md",
        "sops/APIS_Purge_SOP.docx",
        "policies/readme.png",
        "regulations/DGCA_CAR.pdf",   # not an enterprise folder: ignored
    ])
    by = {p.doc_code: p for p in picked}
    assert by["PASSENGER_DATA_POLICY"].version_tag == "v1.0"
    assert by["CYBER_SECURITY_POLICY"].version_tag == "v1.10"
    assert by["APIS_PURGE_SOP"].doc_type == "SOP"
    assert len(picked) == 3


def test_chunker_keeps_clause_refs():
    text = (ROOT / "sample_data/enterprise/policies/Passenger_Data_Policy_v1_APPROVED.md").read_text()
    title, chunks = chunk_document(text.splitlines())
    assert title == "Passenger Data Policy"
    retention = [c for c in chunks if "Retention" in c.heading][0]
    assert retention.section_ref in {"4", "4.1"}
    assert "3 years" in retention.content


def test_demo_airline_policy_and_registers_are_indexable():
    policy_path = "policies/AeroComply_Airline_Compliance_Policy_v1_APPROVED.md"
    info = parse_filename(policy_path)
    assert info is not None
    assert info.doc_code == "AEROCOMPLY_AIRLINE_COMPLIANCE_POLICY"
    assert info.version_tag == "v1.0"
    assert info in select_publishable([policy_path])

    text = (ROOT / "sample_data/enterprise" / policy_path).read_text(encoding="utf-8")
    title, chunks = chunk_document(text.splitlines())
    assert title == "DEMO ONLY - Airline Compliance Policy"
    assert any("illustrative passenger-record retention target" in chunk.content for chunk in chunks)

    registers = ROOT / "sample_data/enterprise/control_registers"
    controls = json.loads((registers / "demo_controls.json").read_text(encoding="utf-8"))
    systems = json.loads((registers / "demo_systems.json").read_text(encoding="utf-8"))
    assert {control["control_code"] for control in controls} == {"DEMO-RET-001", "DEMO-ACCESS-001"}
    assert systems[0]["system_code"] == "DEMO_PASSENGER_RECORDS"

    sop_path = ROOT / "sample_data/enterprise/sops/CARE_Demo_Compliance_SOP_v1.0_APPROVED.md"
    sop = parse_filename("sops/CARE_Demo_Compliance_SOP_v1.0_APPROVED.md")
    assert sop is not None
    assert sop.doc_type == "SOP"
    title, chunks = chunk_document(sop_path.read_text(encoding="utf-8").splitlines())
    assert title == "DEMO ONLY - Compliance Review and Evidence SOP"
    assert chunks


def test_repository_inventory_lists_documents_and_registers(monkeypatch):
    class Result:
        def __init__(self, rows):
            self.rows = rows

        async def fetchall(self):
            return self.rows

    class Connection:
        async def execute(self, query):
            if "FROM enterprise_documents" in query:
                return Result([{"id": 1, "doc_type": "SOP", "doc_code": "DEMO_SOP"}])
            if "FROM controls c" in query:
                return Result([{"code": "DEMO-001", "obligation_count": 2}])
            if "FROM systems s" in query:
                return Result([{"code": "DEMO_SYSTEM", "obligation_count": 1}])
            raise AssertionError("Unexpected repository inventory query")

    connection = Connection()

    @asynccontextmanager
    async def connect(_dsn):
        yield connection

    monkeypatch.setattr("agents.policy_mapping.service.db.connect", connect)
    service = Agent3Service.__new__(Agent3Service)
    service.settings = SimpleNamespace(database_url="postgresql://test")

    result = asyncio.run(service.repository_assets())
    assert result["documents"][0]["doc_code"] == "DEMO_SOP"
    assert result["controls"][0]["obligation_count"] == 2
    assert result["systems"][0]["code"] == "DEMO_SYSTEM"


def test_impact_response_includes_mapping_id_for_approval(monkeypatch):
    class Result:
        async def fetchall(self):
            return [{
                "obligation_id": 7,
                "clause_ref": "4.2",
                "obligation_text": "The sample control shall be reviewed.",
                "severity": "MEDIUM",
                "mapping_status": "MAPPED",
                "mapping_id": 31,
                "target_type": "POLICY_SECTION",
                "target_code": "DEMO_POLICY#4.2",
                "target_name": "Demo policy",
                "section_ref": "4.2",
                "section_heading": "Review",
                "link_type": "DIRECT",
                "relevance_score": 88,
                "current_provision": "The control is reviewed quarterly.",
                "rationale": "Directly addresses the obligation.",
                "review_status": "PROPOSED",
            }]

    class Connection:
        async def execute(self, _query, _params):
            return Result()

    @asynccontextmanager
    async def connect(_dsn):
        yield Connection()

    monkeypatch.setattr("agents.policy_mapping.service.db.connect", connect)
    service = Agent3Service.__new__(Agent3Service)
    service.settings = SimpleNamespace(database_url="postgresql://test")

    result = asyncio.run(service.impact("DEMO_REGULATION"))
    assert result[0]["policies"][0]["mapping_id"] == 31


def test_long_section_is_split():
    lines = ["# Big", "## 1. Huge"] + [("word " * 100).strip(), ""] * 10
    _, chunks = chunk_document(lines, max_words=320)
    assert len(chunks) >= 3 and all(len(c.content.split()) <= 320 for c in chunks)


def test_default_chunking_reduces_repeated_embedding_text():
    lines = ["# Big", "## 1. Huge", " ".join(["word"] * 1200)]
    _, default_chunks = chunk_document(lines)
    _, previous_chunks = chunk_document(lines, max_words=320, overlap_words=40)

    assert sum(len(chunk.content.split()) for chunk in default_chunks) < sum(
        len(chunk.content.split()) for chunk in previous_chunks
    )


def test_tsquery_and_rrf():
    q = build_tsquery("Passenger API records shall be retained for 5 years")
    assert "shall" not in q and "api" in q and "retained" in q
    fused = rrf_fuse([1, 2, 3], [3, 4])
    assert max(fused, key=fused.get) == 3


def test_gpt5_mapping_uses_low_reasoning_and_reduced_completion_cap():
    observed = {}

    class _Chat:
        async def create(self, **kwargs):
            observed.update(kwargs)
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(
                    content='{"mappings":[],"unmapped_reason":"No matching candidate."}'))],
                usage=SimpleNamespace(prompt_tokens=5, completion_tokens=7),
            )

    agent = PolicyControlMappingAgent(
        SimpleNamespace(), SimpleNamespace(chat=SimpleNamespace(completions=_Chat())), None,
    )
    result = asyncio.run(agent._call("gpt-5-nano", [{"role": "user", "content": "synthetic mapping"}]))

    assert result["mappings"] == []
    assert agent.usage["gpt-5-nano"] == {"calls": 1, "prompt_tokens": 5, "completion_tokens": 7}
    assert observed["max_completion_tokens"] == 900
    assert observed["reasoning_effort"] == "low"
    assert "max_tokens" not in observed and "temperature" not in observed
