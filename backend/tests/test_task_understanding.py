"""Tests for #13 task understanding & template draft service."""

from __future__ import annotations

import json
from collections.abc import Iterator
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import BigInteger, create_engine, select
from sqlalchemy.dialects.sqlite import INTEGER as SQLiteInteger
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.deps import get_ai_gateway, get_current_user
from app.core.ai import ModelProviderError, ModelRequest, ModelResponse, Usage
from app.core.ai_gateway import ModelGateway
from app.core.config import Settings
from app.core.errors import AppError
from app.core.security import ROLE_TEACHER, CurrentUser
from app.db.ai_audit import AiModelCallLog
from app.db.audit import OperationLog
from app.db.base import Base
from app.db.session import get_db
from app.main import create_app
from app.modules.ai_review import models as _ai_review_models  # noqa: F401
from app.modules.ai_review.task_schemas import (
    ConfirmTaskDraftRequest,
    GenerateDraftRequest,
    ParsedMaterialBBox,
    ParsedMaterialBlock,
    ParsedMaterialDocument,
    TaskFieldKind,
    TaskFieldStatus,
    TeacherFieldUpdateInput,
    TemplateDraftPayload,
    TemplateSectionDraftInput,
    UpdateTaskDraftRequest,
)
from app.modules.ai_review.task_service import TaskUnderstandingService
from app.modules.ai_review.task_understanding import (
    StructuredOutputValidationError,
    build_task_understanding_request,
    parse_task_understanding_output,
)
from app.modules.ai_review.tasks import execute_task_understanding_job
from app.modules.auth import models as _auth_models  # noqa: F401
from app.modules.experiments.errors import ExperimentErrorCode
from app.modules.experiments.models import (
    Experiment,
    ExperimentStatus,
    SectionAnswerType,
    TaskDraftStatus,
    TaskUnderstandingJob,
    TemplateStatus,
    UnderstandingJobStatus,
)
from app.modules.files import models as _files_models  # noqa: F401
from app.modules.grades import models as _grades_models  # noqa: F401
from app.modules.reports import models as _reports_models  # noqa: F401
from app.modules.review import models as _review_models  # noqa: F401
from app.modules.teaching.models import Course, TeachingStatus
from app.modules.users.models import User, UserRole


@compiles(BigInteger, "sqlite")
def _compile_big_int_sqlite(type_: BigInteger, compiler: object, **kw: object) -> str:
    return compiler.visit_INTEGER(SQLiteInteger(), **kw)  # type: ignore[attr-defined, no-any-return]


class StubProvider:
    def __init__(self, name: str, responses: list[ModelResponse | Exception]) -> None:
        self.name = name
        self.requests: list[ModelRequest] = []
        self._responses = iter(responses)

    def complete(self, request: ModelRequest) -> ModelResponse:
        self.requests.append(request)
        outcome = next(self._responses)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


@pytest.fixture()
def sqlite_session_factory() -> Iterator[sessionmaker[Session]]:
    engine = create_engine(
        "sqlite://",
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


@pytest.fixture()
def seeded_experiment(sqlite_session_factory: sessionmaker[Session]) -> tuple[int, int]:
    with sqlite_session_factory() as db:
        teacher = User(name="张老师", role=UserRole.TEACHER)
        course = Course(
            code="EE101",
            name="模拟电子技术实验",
            academic_year="2026-2027",
            semester=1,
            status=TeachingStatus.ACTIVE,
        )
        db.add_all([teacher, course])
        db.flush()
        experiment = Experiment(
            course_id=course.id,
            title="单级共射放大电路实验",
            status=ExperimentStatus.DRAFT,
            created_by=teacher.id,
        )
        db.add(experiment)
        db.commit()
        return experiment.id, teacher.id


def _sample_materials() -> list[ParsedMaterialDocument]:
    return [
        ParsedMaterialDocument(
            material_id=None,
            file_id=901,
            title="实验一指导书.pdf",
            source_kind="GUIDE",
            parser_version="v1",
            blocks=[
                ParsedMaterialBlock(
                    block_id="blk-1",
                    text="一、实验目的：掌握单级共射放大电路静态工作点调试与电压放大倍数测量方法。",
                    file_id=901,
                    page=1,
                    section_path="1. 实验目的",
                    start_offset=0,
                    end_offset=41,
                ),
                ParsedMaterialBlock(
                    block_id="blk-2",
                    text="二、实验原理：利用三极管共射极组态实现小信号电压放大。",
                    file_id=901,
                    page=1,
                    section_path="2. 实验原理",
                    start_offset=42,
                    end_offset=72,
                ),
                ParsedMaterialBlock(
                    block_id="blk-3",
                    text=(
                        "三、操作要求与关键参数：Vcc=12V，信号源 1kHz、10mVpp 正弦波，"
                        "先测静态再测动态。"
                    ),
                    file_id=901,
                    page=2,
                    section_path="3. 实验步骤",
                    bbox=ParsedMaterialBBox(
                        x=Decimal("0.1000"),
                        y=Decimal("0.2000"),
                        w=Decimal("0.7500"),
                        h=Decimal("0.1200"),
                    ),
                ),
                ParsedMaterialBlock(
                    block_id="blk-4",
                    text=(
                        "四、数据记录与报告规范：记录 Vce、Ic 与 Av，"
                        "提交含电路图与输入输出波形图的实验报告。"
                    ),
                    file_id=901,
                    page=3,
                    section_path="4. 报告要求",
                ),
            ],
        )
    ]


def _valid_model_payload(*, missing_key_params: bool = False, uncertain_data: bool = False) -> str:
    fields = [
        {
            "field_kind": "PURPOSE",
            "status": "PRESENT",
            "content": "掌握单级共射放大电路静态工作点调试与电压放大倍数测量方法。",
            "confidence": 0.96,
            "uncertainty_reason": None,
            "evidences": [
                {
                    "file_id": 901,
                    "block_id": "blk-1",
                    "page": 1,
                    "section_path": "1. 实验目的",
                    "start_offset": 0,
                    "end_offset": 41,
                    "excerpt": "掌握单级共射放大电路静态工作点调试与电压放大倍数测量方法。",
                    "confidence": 0.96,
                }
            ],
        },
        {
            "field_kind": "PRINCIPLE",
            "status": "PRESENT",
            "content": "利用三极管共射极组态实现小信号电压放大。",
            "confidence": 0.94,
            "uncertainty_reason": None,
            "evidences": [
                {
                    "file_id": 901,
                    "block_id": "blk-2",
                    "page": 1,
                    "section_path": "2. 实验原理",
                    "excerpt": "利用三极管共射极组态实现小信号电压放大。",
                    "confidence": 0.94,
                }
            ],
        },
        {
            "field_kind": "OPERATION_REQUIREMENTS",
            "status": "PRESENT",
            "content": "先测量静态工作点，再接入信号源测量动态指标。",
            "confidence": 0.91,
            "uncertainty_reason": None,
            "evidences": [
                {
                    "file_id": 901,
                    "block_id": "blk-3",
                    "page": 2,
                    "section_path": "3. 实验步骤",
                    "bbox": {"x": 0.1, "y": 0.2, "w": 0.75, "h": 0.12},
                    "excerpt": "先测静态再测动态。",
                    "confidence": 0.91,
                }
            ],
        },
        (
            {
                "field_kind": "KEY_PARAMETERS",
                "status": "MISSING",
                "content": None,
                "confidence": 0.85,
                "uncertainty_reason": "材料中未给出负载电阻 RL 具体阻值",
                "evidences": [],
            }
            if missing_key_params
            else {
                "field_kind": "KEY_PARAMETERS",
                "status": "PRESENT",
                "content": "Vcc=12V，输入信号 1kHz、10mVpp 正弦波。",
                "confidence": 0.93,
                "uncertainty_reason": None,
                "evidences": [
                    {
                        "file_id": 901,
                        "block_id": "blk-3",
                        "page": 2,
                        "section_path": "3. 实验步骤",
                        "excerpt": "Vcc=12V，信号源 1kHz、10mVpp 正弦波",
                        "confidence": 0.93,
                    }
                ],
            }
        ),
        (
            {
                "field_kind": "DATA_RECORDING",
                "status": "UNCERTAIN",
                "content": "需记录 Vce、Ic 与 Av（有效数字位数未写明）。",
                "confidence": 0.58,
                "uncertainty_reason": "指导书未明确有效数字保留位数及波形采样点数",
                "evidences": [
                    {
                        "file_id": 901,
                        "block_id": "blk-4",
                        "page": 3,
                        "section_path": "4. 报告要求",
                        "excerpt": "记录 Vce、Ic 与 Av",
                        "confidence": 0.58,
                    }
                ],
            }
            if uncertain_data
            else {
                "field_kind": "DATA_RECORDING",
                "status": "PRESENT",
                "content": "记录 Vce、Ic 与 Av 数据。",
                "confidence": 0.90,
                "uncertainty_reason": None,
                "evidences": [
                    {
                        "file_id": 901,
                        "block_id": "blk-4",
                        "page": 3,
                        "section_path": "4. 报告要求",
                        "excerpt": "记录 Vce、Ic 与 Av",
                        "confidence": 0.90,
                    }
                ],
            }
        ),
        {
            "field_kind": "REPORT_REQUIREMENTS",
            "status": "PRESENT",
            "content": "提交包含电路图、数据表与波形图的实验报告。",
            "confidence": 0.92,
            "uncertainty_reason": None,
            "evidences": [
                {
                    "file_id": 901,
                    "block_id": "blk-4",
                    "page": 3,
                    "section_path": "4. 报告要求",
                    "excerpt": "提交含电路图与输入输出波形图的实验报告。",
                    "confidence": 0.92,
                }
            ],
        },
    ]
    return json.dumps(
        {
            "title": "单级共射放大电路实验",
            "summary": "调试静态工作点并测量动态电压放大倍数。",
            "overall_confidence": 0.89,
            "fields": fields,
            "template": {
                "name": "单级共射放大电路实验报告模板",
                "instructions": "请按模板填写实验数据并附波形截图。",
                "sections": [
                    {
                        "key": "purpose",
                        "title": "实验目的",
                        "guidance": "简述实验目标",
                        "answer_type": "TEXT",
                        "required": True,
                        "sort_order": 0,
                    },
                    {
                        "key": "measurements",
                        "title": "实验数据记录",
                        "guidance": "填入 Vce、Ic、Av",
                        "answer_type": "DATA_TABLE",
                        "required": True,
                        "sort_order": 1,
                    },
                    {
                        "key": "waveform",
                        "title": "输入输出波形",
                        "guidance": "上传示波器截图",
                        "answer_type": "WAVEFORM_IMAGE",
                        "required": True,
                        "sort_order": 2,
                    },
                ],
            },
        },
        ensure_ascii=False,
    )


def _gateway_with_stub(
    session: Session,
    responses: list[ModelResponse | Exception],
    *,
    provider_name: str = "openai",
    fallback_providers: list[str] | None = None,
) -> tuple[ModelGateway, StubProvider]:
    stub = StubProvider(provider_name, responses)
    settings = Settings(
        _env_file=None,
        ai_default_provider=provider_name,
        ai_default_model="test-model",
        ai_fallback_providers=fallback_providers or [],
        ai_max_retries=0,
        ai_retry_backoff_s=0,
    )
    gateway = ModelGateway(
        settings,
        provider_factory=lambda _: stub,
        audit_session=session,
        sleep=lambda _: None,
    )
    return gateway, stub


def test_normal_extraction_persists_draft_template_evidences_and_audit(
    sqlite_session_factory: sessionmaker[Session],
    seeded_experiment: tuple[int, int],
) -> None:
    experiment_id, teacher_id = seeded_experiment
    materials = _sample_materials()

    with sqlite_session_factory() as db:
        gateway, stub = _gateway_with_stub(
            db,
            [
                ModelResponse(
                    provider="openai",
                    model="test-model",
                    content=_valid_model_payload(),
                    usage=Usage(input_tokens=300, output_tokens=220),
                )
            ],
        )
        service = TaskUnderstandingService(db, gateway=gateway)
        job, draft = service.generate_draft_sync(
            experiment_id,
            GenerateDraftRequest(materials=materials, idempotency_key="idem-normal-1"),
            actor_user_id=teacher_id,
        )

        assert job.status is UnderstandingJobStatus.COMPLETED
        assert draft.status is TaskDraftStatus.DRAFT
        assert draft.version == 1
        assert len(draft.fields) == 6
        assert all(field.status is TaskFieldStatus.PRESENT for field in draft.fields)
        assert all(len(field.evidences) >= 1 for field in draft.fields)
        op_field = next(
            f for f in draft.fields if f.field_kind is TaskFieldKind.OPERATION_REQUIREMENTS
        )
        assert op_field.evidences[0].bbox is not None
        assert op_field.evidences[0].bbox.w == Decimal("0.7500")

        assert draft.template is not None
        assert draft.template.status is TemplateStatus.DRAFT
        assert [s.answer_type for s in draft.template.sections] == [
            SectionAnswerType.TEXT,
            SectionAnswerType.DATA_TABLE,
            SectionAnswerType.WAVEFORM_IMAGE,
        ]

        call_logs = db.scalars(select(AiModelCallLog)).all()
        assert len(call_logs) == 1
        assert call_logs[0].operation == "task.understand"
        assert stub.requests[0].messages[0].role == "system"

        op_logs = db.scalars(select(OperationLog)).all()
        assert {log.action for log in op_logs} == {
            "experiment.task_understanding.queued",
            "experiment.task_understanding.completed",
        }


def test_provider_switching_requires_no_business_code_changes(
    sqlite_session_factory: sessionmaker[Session],
    seeded_experiment: tuple[int, int],
) -> None:
    experiment_id, teacher_id = seeded_experiment
    materials = _sample_materials()

    with sqlite_session_factory() as db:
        anthropic_stub = StubProvider(
            "anthropic",
            [
                ModelResponse(
                    provider="anthropic",
                    model="claude-test",
                    content=_valid_model_payload(),
                    usage=Usage(input_tokens=150, output_tokens=120),
                )
            ],
        )
        settings = Settings(
            _env_file=None,
            ai_default_provider="anthropic",
            ai_default_model="claude-test",
            ai_max_retries=0,
        )
        gateway = ModelGateway(
            settings,
            provider_factory=lambda name: anthropic_stub,
            audit_session=db,
            sleep=lambda _: None,
        )
        service = TaskUnderstandingService(db, gateway=gateway)
        job, draft = service.generate_draft_sync(
            experiment_id,
            GenerateDraftRequest(materials=materials, idempotency_key="idem-anthropic"),
            actor_user_id=teacher_id,
        )
        assert job.status is UnderstandingJobStatus.COMPLETED
        assert draft.status is TaskDraftStatus.DRAFT


def test_missing_and_uncertain_fields_preserved_and_gate_confirm(
    sqlite_session_factory: sessionmaker[Session],
    seeded_experiment: tuple[int, int],
) -> None:
    experiment_id, teacher_id = seeded_experiment
    materials = _sample_materials()

    with sqlite_session_factory() as db:
        gateway, _ = _gateway_with_stub(
            db,
            [
                ModelResponse(
                    provider="openai",
                    model="test-model",
                    content=_valid_model_payload(missing_key_params=True, uncertain_data=True),
                    usage=Usage(input_tokens=200, output_tokens=180),
                )
            ],
        )
        service = TaskUnderstandingService(db, gateway=gateway)
        _, draft = service.generate_draft_sync(
            experiment_id,
            GenerateDraftRequest(materials=materials, idempotency_key="idem-uncertain"),
            actor_user_id=teacher_id,
        )

        key_field = next(f for f in draft.fields if f.field_kind is TaskFieldKind.KEY_PARAMETERS)
        data_field = next(f for f in draft.fields if f.field_kind is TaskFieldKind.DATA_RECORDING)
        assert key_field.status is TaskFieldStatus.MISSING
        assert key_field.content is None
        assert "负载电阻" in (key_field.uncertainty_reason or "")
        assert data_field.status is TaskFieldStatus.UNCERTAIN

        with pytest.raises(AppError) as blocked:
            service.confirm_draft(experiment_id, actor_user_id=teacher_id)
        assert blocked.value.code == ExperimentErrorCode.EXPERIMENT_DRAFT_UNCERTAIN.value

        with pytest.raises(AppError) as publish_blocked:
            service.ensure_ready_for_publish(experiment_id)
        assert (
            publish_blocked.value.code == ExperimentErrorCode.EXPERIMENT_TEMPLATE_UNCONFIRMED.value
        )

        updated = service.update_draft(
            experiment_id,
            UpdateTaskDraftRequest(
                title="单级共射放大电路实验（教师修订）",
                summary="补充 RL=2kΩ 并明确有效数字要求。",
                fields=[
                    TeacherFieldUpdateInput(
                        field_kind=TaskFieldKind.KEY_PARAMETERS,
                        status=TaskFieldStatus.PRESENT,
                        content="Vcc=12V, RL=2kΩ, f=1kHz, Vpp=10mV",
                    ),
                    TeacherFieldUpdateInput(
                        field_kind=TaskFieldKind.DATA_RECORDING,
                        status=TaskFieldStatus.PRESENT,
                        content="记录 Vce、Ic、Av，数据保留 3 位有效数字。",
                    ),
                ],
                template=TemplateDraftPayload(
                    name="单级共射放大电路实验报告模板 v1",
                    instructions="数据保留 3 位有效数字。",
                    sections=[
                        TemplateSectionDraftInput(
                            key="purpose",
                            title="实验目的",
                            answer_type=SectionAnswerType.TEXT,
                            required=True,
                            sort_order=0,
                        ),
                        TemplateSectionDraftInput(
                            key="measurements",
                            title="测量数据表",
                            answer_type=SectionAnswerType.DATA_TABLE,
                            required=True,
                            sort_order=1,
                        ),
                    ],
                ),
            ),
            actor_user_id=teacher_id,
        )
        assert updated.title == "单级共射放大电路实验（教师修订）"

        confirmed = service.confirm_draft(
            experiment_id,
            ConfirmTaskDraftRequest(),
            actor_user_id=teacher_id,
        )
        assert confirmed.status is TaskDraftStatus.CONFIRMED
        assert confirmed.template is not None
        assert confirmed.template.status is TemplateStatus.CONFIRMED

        ready_template = service.ensure_ready_for_publish(experiment_id)
        assert ready_template.id == confirmed.template.id

        with pytest.raises(AppError) as locked_edit:
            service.update_draft(
                experiment_id,
                UpdateTaskDraftRequest(
                    title="二次非法修改",
                    fields=[
                        TeacherFieldUpdateInput(
                            field_kind=TaskFieldKind.PURPOSE,
                            status=TaskFieldStatus.PRESENT,
                            content="改写目的",
                        )
                    ],
                ),
                actor_user_id=teacher_id,
            )
        assert locked_edit.value.code == ExperimentErrorCode.EXPERIMENT_DRAFT_LOCKED.value

        with pytest.raises(AppError) as locked_confirm:
            service.confirm_draft(experiment_id, actor_user_id=teacher_id)
        assert locked_confirm.value.code == ExperimentErrorCode.EXPERIMENT_DRAFT_LOCKED.value


@pytest.mark.parametrize(
    "raw_output",
    [
        "not json at all",
        "[]",
        json.dumps({"title": "缺少字段"}),
        _valid_model_payload().replace('"blk-1"', '"non-existent-block"'),
    ],
)
def test_invalid_model_output_fails_loudly_without_silent_repair(
    sqlite_session_factory: sessionmaker[Session],
    seeded_experiment: tuple[int, int],
    raw_output: str,
) -> None:
    experiment_id, teacher_id = seeded_experiment
    materials = _sample_materials()

    with pytest.raises(StructuredOutputValidationError):
        parse_task_understanding_output(raw_output, materials)

    with sqlite_session_factory() as db:
        gateway, _ = _gateway_with_stub(
            db,
            [
                ModelResponse(
                    provider="openai",
                    model="test-model",
                    content=raw_output,
                    usage=Usage(input_tokens=50, output_tokens=20),
                )
            ],
        )
        service = TaskUnderstandingService(db, gateway=gateway)
        job, _ = service.create_or_get_job(
            experiment_id,
            GenerateDraftRequest(materials=materials, idempotency_key=f"bad-{hash(raw_output)}"),
            actor_user_id=teacher_id,
        )
        with pytest.raises(AppError) as caught:
            service.run_job(job.job_id, materials, actor_user_id=teacher_id)
        assert caught.value.code == "AI_STRUCTURED_OUTPUT_INVALID"

        failed_job = service.get_job(experiment_id, job.job_id)
        assert failed_job.status is UnderstandingJobStatus.FAILED
        assert failed_job.error_code == "AI_STRUCTURED_OUTPUT_INVALID"


def test_provider_failure_distinguished_and_recorded_on_job(
    sqlite_session_factory: sessionmaker[Session],
    seeded_experiment: tuple[int, int],
) -> None:
    experiment_id, teacher_id = seeded_experiment
    materials = _sample_materials()

    with sqlite_session_factory() as db:
        gateway, _ = _gateway_with_stub(
            db,
            [
                ModelProviderError(
                    "gateway timeout", retryable=False, error_code="AI_PROVIDER_TIMEOUT"
                )
            ],
        )
        service = TaskUnderstandingService(db, gateway=gateway)
        job, _ = service.create_or_get_job(
            experiment_id,
            GenerateDraftRequest(materials=materials, idempotency_key="provider-fail-1"),
            actor_user_id=teacher_id,
        )
        with pytest.raises(AppError) as caught:
            service.run_job(job.job_id, materials, actor_user_id=teacher_id)
        assert caught.value.status_code == 503
        assert caught.value.code == "AI_PROVIDER_TIMEOUT"

        failed_job = service.get_job(experiment_id, job.job_id)
        assert failed_job.status is UnderstandingJobStatus.FAILED
        assert failed_job.error_code == "AI_PROVIDER_TIMEOUT"


def test_idempotent_duplicate_execution_does_not_create_duplicate_drafts(
    sqlite_session_factory: sessionmaker[Session],
    seeded_experiment: tuple[int, int],
) -> None:
    experiment_id, teacher_id = seeded_experiment
    materials = _sample_materials()

    with sqlite_session_factory() as db:
        gateway, stub = _gateway_with_stub(
            db,
            [
                ModelResponse(
                    provider="openai",
                    model="test-model",
                    content=_valid_model_payload(),
                    usage=Usage(input_tokens=100, output_tokens=80),
                )
            ],
        )
        service = TaskUnderstandingService(db, gateway=gateway)
        first_job, first_draft = service.generate_draft_sync(
            experiment_id,
            GenerateDraftRequest(materials=materials),
            actor_user_id=teacher_id,
        )
        second_job, second_draft = service.generate_draft_sync(
            experiment_id,
            GenerateDraftRequest(materials=materials),
            actor_user_id=teacher_id,
        )
        assert first_job.job_id == second_job.job_id
        assert first_draft.id == second_draft.id
        assert len(stub.requests) == 1


def test_missing_materials_rejected_without_calling_model(
    sqlite_session_factory: sessionmaker[Session],
    seeded_experiment: tuple[int, int],
) -> None:
    experiment_id, teacher_id = seeded_experiment

    with sqlite_session_factory() as db:
        gateway, stub = _gateway_with_stub(db, [])
        service = TaskUnderstandingService(db, gateway=gateway)
        with pytest.raises(AppError) as caught:
            service.create_or_get_job(
                experiment_id,
                GenerateDraftRequest.model_construct(materials=[], idempotency_key="empty"),
                actor_user_id=teacher_id,
            )
        assert caught.value.code == ExperimentErrorCode.EXPERIMENT_MATERIALS_MISSING.value
        assert stub.requests == []


def test_prompt_builder_serializes_parsed_blocks_and_celery_seam_runs(
    sqlite_session_factory: sessionmaker[Session],
    seeded_experiment: tuple[int, int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    experiment_id, teacher_id = seeded_experiment
    materials = _sample_materials()
    req = build_task_understanding_request(materials, experiment_title="测试实验")
    assert len(req.messages) == 2
    assert "blk-1" in str(req.messages[1].content)

    monkeypatch.setattr("app.modules.ai_review.tasks.session_scope", sqlite_session_factory)
    with sqlite_session_factory() as db:
        service = TaskUnderstandingService(db)
        job, created = service.create_or_get_job(
            experiment_id,
            GenerateDraftRequest(materials=materials, idempotency_key="celery-seam-1"),
            actor_user_id=teacher_id,
        )
        assert created is True

    result = execute_task_understanding_job(
        job.job_id,
        [doc.model_dump(mode="json") for doc in materials],
        actor_user_id=teacher_id,
        gateway_factory=lambda session: _gateway_with_stub(
            session,
            [
                ModelResponse(
                    provider="openai",
                    model="test-model",
                    content=_valid_model_payload(),
                    usage=Usage(input_tokens=110, output_tokens=90),
                )
            ],
        )[0],
    )
    assert result["status"] == "COMPLETED"
    assert result["draft_id"] is not None

    with sqlite_session_factory() as db:
        stored_job = db.get(TaskUnderstandingJob, job.job_id)
        assert stored_job is not None
        assert stored_job.status is UnderstandingJobStatus.COMPLETED


def test_http_endpoints_lifecycle(
    sqlite_session_factory: sessionmaker[Session],
    seeded_experiment: tuple[int, int],
) -> None:
    experiment_id, teacher_id = seeded_experiment
    materials = _sample_materials()
    app = create_app(Settings(_env_file=None, app_env="test"))

    def override_db() -> Iterator[Session]:
        with sqlite_session_factory() as session:
            yield session

    def override_user() -> CurrentUser:
        return CurrentUser(
            user_id=teacher_id,
            name="张老师",
            role=ROLE_TEACHER,
            class_ids=(),
            course_ids=(),
        )

    def override_gateway() -> ModelGateway:
        stub = StubProvider(
            "openai",
            [
                ModelResponse(
                    provider="openai",
                    model="test-model",
                    content=_valid_model_payload(),
                    usage=Usage(input_tokens=120, output_tokens=100),
                )
            ],
        )
        return ModelGateway(
            Settings(_env_file=None, ai_default_provider="openai", ai_default_model="test-model"),
            provider_factory=lambda _: stub,
            sleep=lambda _: None,
        )

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    app.dependency_overrides[get_ai_gateway] = override_gateway

    # Patch background execution to use sqlite_session_factory + stub gateway
    import app.modules.ai_review.tasks as tasks_mod

    orig_exec = tasks_mod.execute_task_understanding_job

    def stub_exec(
        job_id: int, materials_payload: list[dict[str, object]], **kwargs: object
    ) -> dict[str, object]:
        with sqlite_session_factory() as session:
            gateway = override_gateway()
            svc = TaskUnderstandingService(session, gateway=gateway)
            docs = [ParsedMaterialDocument.model_validate(item) for item in materials_payload]
            job = svc.run_job(job_id, docs)
            return job.model_dump(mode="json")

    tasks_mod.execute_task_understanding_job = stub_exec  # type: ignore[assignment]
    try:
        with TestClient(app) as client:
            resp = client.post(
                f"/api/v1/experiments/{experiment_id}/template-drafts",
                headers={"Idempotency-Key": "http-idem-1"},
                json={"materials": [doc.model_dump(mode="json") for doc in materials]},
            )
            assert resp.status_code == 202
            job_id = resp.json()["data"]["job_id"]

            job_resp = client.get(
                f"/api/v1/experiments/{experiment_id}/template-drafts/jobs/{job_id}"
            )
            assert job_resp.status_code == 200
            assert job_resp.json()["data"]["status"] == "COMPLETED"

            draft_resp = client.get(f"/api/v1/experiments/{experiment_id}/template-drafts")
            assert draft_resp.status_code == 200
            assert draft_resp.json()["data"]["status"] == "DRAFT"

            confirm_resp = client.post(
                f"/api/v1/experiments/{experiment_id}/template-drafts/confirm"
            )
            assert confirm_resp.status_code == 200
            assert confirm_resp.json()["data"]["status"] == "CONFIRMED"

            tpl_resp = client.get(f"/api/v1/experiments/{experiment_id}/template")
            assert tpl_resp.status_code == 200
            assert tpl_resp.json()["data"]["status"] == "CONFIRMED"
    finally:
        tasks_mod.execute_task_understanding_job = orig_exec
