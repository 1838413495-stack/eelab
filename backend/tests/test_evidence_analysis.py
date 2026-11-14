"""多模态证据分析与数值核验服务测试（issue #14）。"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import BigInteger, create_engine, select
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.deps import get_ai_gateway, get_current_user
from app.core.ai import ModelProviderError, ModelRequest, ModelResponse, Usage
from app.core.ai_gateway import ModelGateway
from app.core.config import Settings
from app.core.response import PageParams
from app.core.security import ROLE_ADMIN, CurrentUser
from app.db.ai_audit import AiModelCallLog
from app.db.base import Base
from app.db.session import get_db
from app.main import create_app
from app.modules.ai_review.errors import AiReviewErrorCode
from app.modules.ai_review.evidence_extractor import (
    EvidenceStructuredOutputError,
    MultimodalEvidenceExtractor,
    build_evidence_extraction_request,
    parse_and_validate_extraction_output,
)
from app.modules.ai_review.evidence_schemas import (
    AnalyzeReportEvidenceRequest,
    ArtifactMediaKind,
    CodeLineRange,
    EvidenceAnchor,
    ImageBBox,
    ModelEvidenceExtractionOutput,
    ObservedCircuitInfo,
    ObservedMeasurement,
    ParsedReportArtifact,
    ParsedReportBlock,
    TableCellLocation,
    TheoreticalTargetSpec,
    VerificationVerdict,
)
from app.modules.ai_review.evidence_service import EvidenceAnalysisService
from app.modules.ai_review.models import (
    AiEvidence,
    AiReviewResult,
    EvidenceKind,
    EvidenceSource,
    JobStatus,
    ResultStatus,
    Rubric,
    RubricDimension,
    RubricStatus,
    RubricVersion,
    RubricVersionStatus,
)
from app.modules.ai_review.numeric_verifier import (
    NumericVerifier,
    convert_quantity,
    evaluate_formula_expression,
)
from app.modules.experiments.models import (
    Experiment,
    ExperimentStatus,
    ReportTemplate,
    TemplateSource,
    TemplateStatus,
)
from app.modules.reports.models import (
    Report,
    ReportSource,
    ReportStatus,
    ReportVersion,
    VersionKind,
)
from app.modules.teaching.models import Course, TeachingStatus
from app.modules.users.models import User, UserRole, UserStatus


@compiles(BigInteger, "sqlite")
def _compile_bigint_sqlite(element: Any, compiler: Any, **kw: Any) -> str:
    return "INTEGER"


class StubProvider:
    def __init__(self, name: str, responses: list[ModelResponse | Exception]) -> None:
        self.name = name
        self.requests: list[ModelRequest] = []
        self._responses = iter(responses)

    def complete(self, request: ModelRequest) -> ModelResponse:
        self.requests.append(request)
        item = next(self._responses)
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture
def db_session_factory() -> Iterator[sessionmaker[Session]]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    try:
        yield factory
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


@pytest.fixture
def db(db_session_factory: sessionmaker[Session]) -> Iterator[Session]:
    with db_session_factory() as session:
        yield session


def _seed_report_context(db: Session) -> dict[str, Any]:
    teacher = User(
        student_no="T001",
        name="张老师",
        role=UserRole.TEACHER,
        status=UserStatus.ACTIVE,
        email="teacher@eelab.test",
    )
    student = User(
        student_no="S2026001",
        name="李同学",
        role=UserRole.STUDENT,
        status=UserStatus.ACTIVE,
        email="student@eelab.test",
    )
    db.add_all([teacher, student])
    db.flush()

    course = Course(
        code="EE301",
        name="模拟电子技术实验",
        academic_year="2026-2027",
        semester=1,
        status=TeachingStatus.ACTIVE,
    )
    db.add(course)
    db.flush()

    experiment = Experiment(
        course_id=course.id,
        title="RC一阶低通滤波与放大电路",
        status=ExperimentStatus.PUBLISHED,
        max_score=Decimal("100.00"),
        created_by=teacher.id,
    )
    db.add(experiment)
    db.flush()

    template = ReportTemplate(
        experiment_id=experiment.id,
        version=1,
        status=TemplateStatus.CONFIRMED,
        source=TemplateSource.TEACHER_AUTHORED,
        name="标准模板",
        confirmed_by=teacher.id,
    )
    db.add(template)
    db.flush()

    rubric = Rubric(
        name="默认量规",
        experiment_id=experiment.id,
        owner_id=teacher.id,
        status=RubricStatus.ACTIVE,
    )
    db.add(rubric)
    db.flush()
    rubric_version = RubricVersion(
        rubric_id=rubric.id,
        version=1,
        status=RubricVersionStatus.ACTIVE,
        total_score=Decimal("100.00"),
    )
    db.add(rubric_version)
    db.flush()
    dim_data = RubricDimension(
        rubric_version_id=rubric_version.id,
        key="cutoff_freq",
        name="测量与误差分析",
        weight_percent=Decimal("40.00"),
        max_score=Decimal("40.00"),
        sort_order=1,
    )
    db.add(dim_data)
    db.flush()

    report = Report(
        experiment_id=experiment.id,
        student_id=student.id,
        template_id=template.id,
        title="实验三报告",
        status=ReportStatus.SUBMITTED,
        source=ReportSource.ONLINE,
        latest_version=2,
        submitted_version=1,
        updated_by=student.id,
    )
    db.add(report)
    db.flush()

    v1 = ReportVersion(
        report_id=report.id,
        version=1,
        kind=VersionKind.SUBMISSION,
        content={"sections": {"data_table": "fc=1.59kHz"}},
        content_hash="hash-v1",
        created_by=student.id,
    )
    v2 = ReportVersion(
        report_id=report.id,
        version=2,
        kind=VersionKind.DRAFT,
        content={"sections": {"data_table": "fc=9.99kHz"}},
        content_hash="hash-v2",
        created_by=student.id,
    )
    db.add_all([v1, v2])
    db.commit()

    return {
        "teacher": teacher,
        "student": student,
        "experiment": experiment,
        "rubric_version": rubric_version,
        "dimension": dim_data,
        "report": report,
    }


def _sample_artifact(
    *,
    report_id: int,
    report_version: int = 1,
    unreadable_scope: bool = False,
) -> ParsedReportArtifact:
    return ParsedReportArtifact(
        report_id=report_id,
        report_version=report_version,
        parser_version="v1",
        blocks=[
            ParsedReportBlock(
                block_id="blk_text_1",
                source=EvidenceSource.REPORT,
                media_kind=ArtifactMediaKind.TEXT,
                section_key="principle",
                page=1,
                start_offset=0,
                end_offset=38,
                text="采用标准 RC 一阶低通滤波器，R=10kohm, C=10nF。",
                ocr_confidence=Decimal("0.98"),
            ),
            ParsedReportBlock(
                block_id="blk_formula_1",
                source=EvidenceSource.REPORT,
                media_kind=ArtifactMediaKind.FORMULA,
                section_key="principle",
                page=1,
                start_offset=40,
                end_offset=64,
                formula_latex=r"f_c = 1 / (2 * pi * R * C)",
                ocr_confidence=Decimal("0.95"),
            ),
            ParsedReportBlock(
                block_id="blk_table_1",
                source=EvidenceSource.REPORT,
                media_kind=ArtifactMediaKind.TABLE,
                section_key="measurement_table",
                page=2,
                table_headers=["参数", "实测值", "条件"],
                table_rows=[["截止频率 fc", "1.61 kHz", "Vin=2Vpp"]],
                ocr_confidence=Decimal("0.96"),
            ),
            ParsedReportBlock(
                block_id="blk_circuit_1",
                source=EvidenceSource.REPORT,
                media_kind=ArtifactMediaKind.CIRCUIT_IMAGE,
                section_key="circuit_diagram",
                file_id=9001,
                page=2,
                bbox=ImageBBox(
                    x=Decimal("0.10"), y=Decimal("0.20"), w=Decimal("0.60"), h=Decimal("0.35")
                ),
                image_ref="file://9001",
                image_mime_type="image/png",
                ocr_confidence=Decimal("0.91"),
            ),
            ParsedReportBlock(
                block_id="blk_scope_1",
                source=EvidenceSource.REPORT,
                media_kind=ArtifactMediaKind.OSCILLOSCOPE_IMAGE,
                section_key="waveform",
                file_id=9002,
                page=3,
                bbox=ImageBBox(
                    x=Decimal("0.15"), y=Decimal("0.25"), w=Decimal("0.70"), h=Decimal("0.40")
                ),
                image_ref="file://9002" if not unreadable_scope else None,
                image_mime_type="image/png",
                ocr_confidence=Decimal("0.45") if unreadable_scope else Decimal("0.90"),
                unreadable=unreadable_scope,
                unreadable_reason=(
                    "示波器网格模糊，无法读取时基与峰峰值" if unreadable_scope else None
                ),
            ),
        ],
    )


def _sample_targets() -> list[TheoreticalTargetSpec]:
    return [
        TheoreticalTargetSpec(
            target_key="cutoff_freq",
            quantity_name="截止频率",
            expected_unit="Hz",
            formula_expression="1 / (2 * pi * R * C)",
            parameters={"R": "10kohm", "C": "10nF"},
            tolerance_percent=5.0,
            allowed_topologies=["RC低通滤波器", "有源低通滤波器"],
            required_conditions=["Vin"],
            dimension_key="cutoff_freq",
        )
    ]


def _sample_model_json() -> str:
    payload = {
        "summary": "报告包含 RC 一阶低通电路、公式、表格数据及示波器波形截图。",
        "circuits": [
            {
                "block_id": "blk_circuit_1",
                "topology_label": "RC低通滤波器",
                "components": {"R": "10kohm", "C": "10nF"},
                "operating_conditions": {"Vin": "2Vpp"},
                "notes": "电阻与电容串联构成一阶低通",
                "confidence": "0.92",
                "anchors": [
                    {
                        "block_id": "blk_circuit_1",
                        "source": "REPORT",
                        "kind": "IMAGE",
                        "section_key": "circuit_diagram",
                        "file_id": 9001,
                        "page": 2,
                        "bbox": {"x": "0.10", "y": "0.20", "w": "0.60", "h": "0.35"},
                        "excerpt": "RC低通电路截图（R=10kΩ, C=10nF）",
                    }
                ],
            }
        ],
        "measurements": [
            {
                "measurement_key": "cutoff_freq",
                "quantity_name": "截止频率",
                "value": 1.61,
                "unit": "kHz",
                "raw_text": "1.61 kHz",
                "condition_tags": {"Vin": "2Vpp"},
                "confidence": "0.95",
                "anchors": [
                    {
                        "block_id": "blk_table_1",
                        "source": "REPORT",
                        "kind": "TABLE",
                        "section_key": "measurement_table",
                        "page": 2,
                        "table_cell": {"row": 0, "column": 1, "header": "实测值"},
                        "excerpt": "截止频率 fc = 1.61 kHz",
                    }
                ],
            }
        ],
        "formulas": [
            {
                "formula_key": "fc_formula",
                "expression": "1 / (2 * pi * R * C)",
                "variables": {"R": "10kohm", "C": "10nF"},
                "confidence": "0.96",
                "anchors": [
                    {
                        "block_id": "blk_formula_1",
                        "source": "REPORT",
                        "kind": "FORMULA",
                        "section_key": "principle",
                        "page": 1,
                        "start_offset": 40,
                        "end_offset": 64,
                        "excerpt": "f_c = 1 / (2 * pi * R * C)",
                    }
                ],
            }
        ],
        "waveforms": [
            {
                "block_id": "blk_scope_1",
                "channel": "CH1",
                "metrics": {"Vpp": "1.41V", "freq": "1.61kHz"},
                "confidence": "0.90",
                "anchors": [
                    {
                        "block_id": "blk_scope_1",
                        "source": "REPORT",
                        "kind": "IMAGE",
                        "section_key": "waveform",
                        "file_id": 9002,
                        "page": 3,
                        "bbox": {"x": "0.15", "y": "0.25", "w": "0.70", "h": "0.40"},
                        "excerpt": "CH1 输出衰减至 0.707 倍处的示波器波形",
                    }
                ],
            }
        ],
        "uncertainties": [],
    }
    return json.dumps(payload, ensure_ascii=False)


def _gateway_with_response(db: Session, response_text: str | Exception) -> ModelGateway:
    settings = Settings(
        _env_file=None,
        ai_default_provider="stub",
        ai_default_model="vision-test",
        ai_fallback_providers=[],
        ai_max_retries=0,
    )
    if isinstance(response_text, Exception):
        provider = StubProvider("stub", [response_text])
    else:
        provider = StubProvider(
            "stub",
            [
                ModelResponse(
                    provider="stub",
                    model="vision-test",
                    content=response_text,
                    usage=Usage(input_tokens=200, output_tokens=120),
                    request_id="req-1",
                )
            ],
        )
    return ModelGateway(settings, provider_factory=lambda _: provider, audit_session=db)


def test_multimodal_request_builder_produces_provider_neutral_blocks(db: Session) -> None:
    ctx = _seed_report_context(db)
    artifact = _sample_artifact(report_id=ctx["report"].id, report_version=1)
    request, unreadable = build_evidence_extraction_request(artifact, _sample_targets())

    assert unreadable == []
    user_blocks = request.messages[1].content
    assert isinstance(user_blocks, list)
    assert user_blocks[0]["type"] == "text"
    image_blocks = [b for b in user_blocks if b["type"] == "image"]
    assert len(image_blocks) == 2
    assert {b["block_id"] for b in image_blocks} == {"blk_circuit_1", "blk_scope_1"}


def test_normal_evidence_extraction_image_table_and_numeric_verification(db: Session) -> None:
    ctx = _seed_report_context(db)
    report = ctx["report"]
    gateway = _gateway_with_response(db, _sample_model_json())
    service = EvidenceAnalysisService(db, gateway=gateway)

    req = AnalyzeReportEvidenceRequest(
        report_version=1,
        artifact=_sample_artifact(report_id=report.id, report_version=1),
        targets=_sample_targets(),
        dimension_map={"cutoff_freq": ctx["dimension"].id},
    )
    job, result = service.analyze_sync(report.id, req, actor_user_id=ctx["teacher"].id)

    assert job.status is JobStatus.COMPLETED
    assert job.report_version == 1
    assert result.status is ResultStatus.PENDING_REVIEW
    assert result.verification is not None
    assert result.verification.within_tolerance_count == 1
    item = result.verification.items[0]
    assert item.verdict is VerificationVerdict.WITHIN_TOLERANCE
    assert item.theoretical_value == pytest.approx(1591.5494, rel=1e-4)
    assert item.measured_value == pytest.approx(1610.0, rel=1e-6)
    assert item.relative_error_percent == pytest.approx(1.159, rel=1e-2)

    evidences = db.scalars(select(AiEvidence).where(AiEvidence.result_id == result.result_id)).all()
    assert len(evidences) >= 4
    assert all(ev.report_version == 1 for ev in evidences)
    table_ev = next(ev for ev in evidences if ev.kind is EvidenceKind.TABLE)
    assert table_ev.locator == {
        "row": 0,
        "column": 1,
        "header": "实测值",
        "block_id": "blk_table_1",
    }
    image_ev = next(ev for ev in evidences if ev.section_key == "circuit_diagram")
    assert image_ev.locator is not None and image_ev.locator["w"] == 0.6

    audit_logs = db.scalars(select(AiModelCallLog)).all()
    assert len(audit_logs) == 1
    assert audit_logs[0].operation == "evidence.extract"


def test_numeric_verifier_covers_unit_conversion_tolerance_boundary_and_alternatives() -> None:
    assert convert_quantity(2.5, "kΩ", "ohm") == pytest.approx(2500.0)
    computed = evaluate_formula_expression("1 / (2 * pi * R * C)", {"R": "10kohm", "C": "10nF"})
    assert computed == pytest.approx(1591.54943, rel=1e-5)

    anchor = EvidenceAnchor(
        block_id="blk_1",
        source=EvidenceSource.REPORT,
        kind=EvidenceKind.TABLE,
        page=1,
        table_cell=TableCellLocation(row=0, column=1),
        excerpt="fc=1.75kHz",
    )
    extraction = ModelEvidenceExtractionOutput(
        summary="测试核验",
        circuits=[
            ObservedCircuitInfo(
                block_id="blk_c",
                topology_label="Sallen-Key 二阶低通滤波",
                operating_conditions={"Vin": "2Vpp"},
                confidence=Decimal("0.92"),
                anchors=[anchor],
            )
        ],
        measurements=[
            ObservedMeasurement(
                measurement_key="cutoff_freq",
                quantity_name="截止频率",
                value=1.75,
                unit="kHz",
                raw_text="1.75 kHz",
                condition_tags={"Vin": "2Vpp"},
                confidence=Decimal("0.94"),
                anchors=[anchor],
            )
        ],
    )

    # 1) 超出 5% 容差边界
    verifier = NumericVerifier()
    summary_out = verifier.verify(
        extraction,
        [
            TheoreticalTargetSpec(
                target_key="cutoff_freq",
                quantity_name="截止频率",
                expected_unit="Hz",
                formula_expression="1 / (2 * pi * R * C)",
                parameters={"R": "10kohm", "C": "10nF"},
                tolerance_percent=5.0,
                allowed_topologies=["RC低通滤波器", "Sallen-Key 二阶低通滤波"],
                required_conditions=["Vin"],
            )
        ],
    )
    assert summary_out.out_of_tolerance_count == 1
    assert summary_out.items[0].verdict is VerificationVerdict.OUT_OF_TOLERANCE
    assert any(u.code == "NUMERIC_OUT_OF_TOLERANCE" for u in summary_out.uncertainties)

    # 2) 非预设但可能合理的替代电路方案：不判死刑，标为 NEEDS_HUMAN_REVIEW
    summary_alt = verifier.verify(
        extraction,
        [
            TheoreticalTargetSpec(
                target_key="cutoff_freq",
                quantity_name="截止频率",
                expected_unit="Hz",
                expected_value=1591.55,
                allowed_topologies=["RC低通滤波器"],
            )
        ],
    )
    assert summary_alt.needs_review_count == 1
    assert any(u.code == "CIRCUIT_TOPOLOGY_UNCONFIRMED" for u in summary_alt.uncertainties)


def test_missing_conditions_contradictions_unreadable_image_and_low_confidence(db: Session) -> None:
    ctx = _seed_report_context(db)
    report = ctx["report"]

    # 两处测量矛盾 + 缺少条件 + 图片不可识别 + 低置信
    payload = {
        "summary": "存在数值矛盾与不可识别波形。",
        "circuits": [],
        "measurements": [
            {
                "measurement_key": "cutoff_freq",
                "quantity_name": "截止频率",
                "value": 1.60,
                "unit": "kHz",
                "raw_text": "1.60 kHz",
                "condition_tags": {},
                "confidence": "0.60",
                "anchors": [
                    {
                        "block_id": "blk_table_1",
                        "source": "REPORT",
                        "kind": "TABLE",
                        "page": 2,
                        "table_cell": {"row": 0, "column": 1},
                        "excerpt": "1.60 kHz",
                    }
                ],
            },
            {
                "measurement_key": "cutoff_freq",
                "quantity_name": "截止频率",
                "value": 2.40,
                "unit": "kHz",
                "raw_text": "2.40 kHz",
                "condition_tags": {},
                "confidence": "0.88",
                "anchors": [
                    {
                        "block_id": "blk_text_1",
                        "source": "REPORT",
                        "kind": "TEXT",
                        "page": 1,
                        "start_offset": 0,
                        "end_offset": 20,
                        "excerpt": "2.40 kHz",
                    }
                ],
            },
        ],
        "formulas": [],
        "waveforms": [],
        "uncertainties": [],
    }
    gateway = _gateway_with_response(db, json.dumps(payload, ensure_ascii=False))
    service = EvidenceAnalysisService(db, gateway=gateway)

    req = AnalyzeReportEvidenceRequest(
        report_version=1,
        low_confidence_threshold=Decimal("0.75"),
        artifact=_sample_artifact(report_id=report.id, report_version=1, unreadable_scope=True),
        targets=_sample_targets(),
    )
    job, result = service.analyze_sync(report.id, req, actor_user_id=ctx["teacher"].id)

    assert job.status is JobStatus.PARTIAL_FAILED
    codes = {u.code for u in result.uncertainties}
    assert "IMAGE_UNREADABLE" in codes
    assert "OCR_LOW_CONFIDENCE" in codes
    assert "MEASUREMENT_LOW_CONFIDENCE" in codes
    assert "DATA_CONTRADICTION" in codes


def test_missing_required_conditions_triggers_uncertainty() -> None:
    anchor = EvidenceAnchor(
        block_id="blk_1",
        source=EvidenceSource.REPORT,
        kind=EvidenceKind.TEXT,
        section_key="results",
        start_offset=0,
        end_offset=12,
        excerpt="Av=10",
    )
    extraction = ModelEvidenceExtractionOutput(
        summary="缺少输入频率条件",
        measurements=[
            ObservedMeasurement(
                measurement_key="gain",
                quantity_name="电压增益",
                value=10.0,
                unit="V/V",
                raw_text="10 V/V",
                condition_tags={},
                confidence=Decimal("0.91"),
                anchors=[anchor],
            )
        ],
    )
    summary = NumericVerifier().verify(
        extraction,
        [
            TheoreticalTargetSpec(
                target_key="gain",
                quantity_name="电压增益",
                expected_unit="V/V",
                expected_value=10.0,
                required_conditions=["input_freq"],
            )
        ],
    )
    assert summary.needs_review_count == 1
    assert summary.uncertainties[0].code == "EXPERIMENTAL_CONDITION_MISSING"


def test_invalid_model_output_and_missing_anchors_are_rejected(db: Session) -> None:
    ctx = _seed_report_context(db)
    artifact = _sample_artifact(report_id=ctx["report"].id, report_version=1)

    with pytest.raises(EvidenceStructuredOutputError):
        parse_and_validate_extraction_output("not json", artifact)

    hallucinated = json.dumps(
        {
            "summary": "引用了不存在块",
            "circuits": [],
            "measurements": [
                {
                    "measurement_key": "cutoff_freq",
                    "quantity_name": "截止频率",
                    "value": 1.6,
                    "unit": "kHz",
                    "raw_text": "1.6 kHz",
                    "confidence": "0.9",
                    "anchors": [
                        {
                            "block_id": "blk_nonexistent",
                            "source": "REPORT",
                            "kind": "TEXT",
                            "page": 1,
                            "excerpt": "1.6 kHz",
                        }
                    ],
                }
            ],
            "formulas": [],
            "waveforms": [],
            "uncertainties": [],
        }
    )
    with pytest.raises(EvidenceStructuredOutputError):
        parse_and_validate_extraction_output(hallucinated, artifact)


def test_provider_failure_raises_503_and_marks_job_failed(db: Session) -> None:
    ctx = _seed_report_context(db)
    report = ctx["report"]
    gateway = _gateway_with_response(db, ModelProviderError("timeout", retryable=False))
    service = EvidenceAnalysisService(db, gateway=gateway)

    req = AnalyzeReportEvidenceRequest(
        report_version=1,
        artifact=_sample_artifact(report_id=report.id, report_version=1),
        targets=_sample_targets(),
    )
    job, created = service.create_or_get_job(report.id, req, actor_user_id=ctx["teacher"].id)
    assert created is True

    with pytest.raises(Exception) as exc_info:
        service.run_job(job.job_id, report.id, req, actor_user_id=ctx["teacher"].id)
    assert getattr(exc_info.value, "status_code", None) == 503

    failed_job = service.get_job(job.job_id, report_id=report.id)
    assert failed_job.status is JobStatus.FAILED


def test_pinned_report_version_and_idempotency_prevent_duplicate_results(db: Session) -> None:
    ctx = _seed_report_context(db)
    report = ctx["report"]
    gateway = _gateway_with_response(db, _sample_model_json())
    service = EvidenceAnalysisService(db, gateway=gateway)

    req = AnalyzeReportEvidenceRequest(
        report_version=1,
        idempotency_key="idem-report-v1",
        artifact=_sample_artifact(report_id=report.id, report_version=1),
        targets=_sample_targets(),
    )
    job1, res1 = service.analyze_sync(report.id, req, actor_user_id=ctx["teacher"].id)
    job2, res2 = service.analyze_sync(report.id, req, actor_user_id=ctx["teacher"].id)

    assert job1.job_id == job2.job_id
    assert res1.result_id == res2.result_id
    assert len(db.scalars(select(AiReviewResult)).all()) == 1

    # 报告最新草稿已到 v2，但 v1 证据始终只指向 report_version=1
    v1_evidences, _total = service.list_report_evidences(
        report.id, report_version=1, page=PageParams(page=1, page_size=100)
    )
    assert v1_evidences and all(ev.report_version == 1 for ev in v1_evidences)


def test_partial_failure_preserves_usable_evidences(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = _seed_report_context(db)
    report = ctx["report"]
    gateway = _gateway_with_response(db, _sample_model_json())

    class FailingVerifier(NumericVerifier):
        def verify(self, extraction: Any, targets: Any) -> Any:
            raise RuntimeError("sympy backend unavailable")

    service = EvidenceAnalysisService(db, gateway=gateway, verifier=FailingVerifier())
    req = AnalyzeReportEvidenceRequest(
        report_version=1,
        artifact=_sample_artifact(report_id=report.id, report_version=1),
        targets=_sample_targets(),
    )
    job, result = service.analyze_sync(report.id, req, actor_user_id=ctx["teacher"].id)

    assert job.status is JobStatus.PARTIAL_FAILED
    assert job.error_code == AiReviewErrorCode.AI_NUMERIC_VERIFICATION_FAILED.value
    assert len(result.evidences) >= 4
    assert any(
        u.code == AiReviewErrorCode.AI_NUMERIC_VERIFICATION_FAILED.value
        for u in result.uncertainties
    )


def test_provider_switching_keeps_business_extractor_unchanged(db: Session) -> None:
    ctx = _seed_report_context(db)
    artifact = _sample_artifact(report_id=ctx["report"].id, report_version=1)
    targets = _sample_targets()

    outputs: list[ModelEvidenceExtractionOutput] = []
    for provider_name in ("openai", "anthropic"):
        settings = Settings(
            _env_file=None,
            ai_default_provider=provider_name,
            ai_default_model="model-x",
            ai_fallback_providers=[],
            ai_max_retries=0,
        )
        provider = StubProvider(
            provider_name,
            [
                ModelResponse(
                    provider=provider_name,
                    model="model-x",
                    content=_sample_model_json(),
                    usage=Usage(input_tokens=10, output_tokens=10),
                )
            ],
        )
        gateway = ModelGateway(
            settings,
            provider_factory=lambda _name, p=provider: p,
            audit_session=db,
        )
        outputs.append(MultimodalEvidenceExtractor(gateway).extract(artifact, targets))

    assert outputs[0] == outputs[1]


def test_http_endpoints_create_job_and_query_evidence(
    db_session_factory: sessionmaker[Session],
) -> None:
    with db_session_factory() as seed_db:
        ctx = _seed_report_context(seed_db)
        report_id = ctx["report"].id

    gateway = _gateway_with_response(db_session_factory(), _sample_model_json())

    @contextmanager
    def _test_session_scope() -> Iterator[Session]:
        session = db_session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    import app.modules.ai_review.tasks as ai_tasks

    original_scope = ai_tasks.session_scope
    ai_tasks.session_scope = _test_session_scope  # type: ignore[assignment]

    app = create_app(Settings(_env_file=None, app_env="test"))

    def _override_db() -> Iterator[Session]:
        with db_session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_ai_gateway] = lambda: gateway
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        user_id=ctx["teacher"].id,
        name=ctx["teacher"].name,
        role=ROLE_ADMIN,
    )

    try:
        with TestClient(app) as client:
            resp = client.post(
                f"/api/v1/ai-reviews/reports/{report_id}/evidence-jobs",
                headers={"Idempotency-Key": "http-idem-1"},
                json={
                    "report_version": 1,
                    "artifact": _sample_artifact(report_id=report_id, report_version=1).model_dump(
                        mode="json"
                    ),
                    "targets": [t.model_dump(mode="json") for t in _sample_targets()],
                },
            )
            assert resp.status_code == 202
            job_id = resp.json()["data"]["job_id"]

            job_resp = client.get(f"/api/v1/ai-reviews/jobs/{job_id}")
            assert job_resp.status_code == 200
            assert job_resp.json()["data"]["status"] == "COMPLETED"

            ev_resp = client.get(
                f"/api/v1/ai-reviews/reports/{report_id}/evidence?report_version=1"
            )
            assert ev_resp.status_code == 200
            assert ev_resp.json()["data"]["total"] >= 4

            unc_resp = client.get(
                f"/api/v1/ai-reviews/reports/{report_id}/uncertainties?report_version=1"
            )
            assert unc_resp.status_code == 200

            res_resp = client.get(f"/api/v1/ai-reviews/reports/{report_id}/result")
            assert res_resp.status_code == 200
            assert res_resp.json()["data"]["report_version"] == 1
    finally:
        ai_tasks.session_scope = original_scope


def test_code_range_locator_validation() -> None:
    anchor = EvidenceAnchor(
        block_id="blk_code",
        source=EvidenceSource.REPORT,
        kind=EvidenceKind.CODE,
        section_key="simulation_code",
        code_range=CodeLineRange(line_from=3, line_to=12),
        excerpt="Vout = -R2/R1 * Vin",
    )
    assert anchor.code_range is not None
    assert anchor.code_range.line_to == 12
