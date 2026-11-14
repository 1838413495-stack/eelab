"""IMPORTED 报告解析与流水线前置两段（MATERIAL_PARSE / EVIDENCE_EXTRACT）测试（#11）。"""

from __future__ import annotations

import io
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import ROLE_ADMIN, ROLE_STUDENT, ROLE_TEACHER, CurrentUser
from app.core.storage import StorageUnavailable
from app.modules.ai_review import parsing_steps, steps
from app.modules.ai_review.models import JobStage
from app.modules.ai_review.service import AiReviewService
from app.modules.experiments.models import ExperimentMaterial, MaterialKind
from app.modules.files.models import File, FileCategory, FileStatus, FileVisibility
from app.modules.reports import imported_parser, parsing
from app.modules.reports.errors import ParseFailure
from app.modules.reports.models import (
    AnomalyStatus,
    Report,
    ReportAnomaly,
    ReportAnomalyKind,
    ReportSource,
    ReportVersion,
)
from app.modules.reports.parsing import ParseContext, section_plain_text
from app.modules.reports.service import ImportItem, ReportService
from tests.test_files_api import FakeStorage


def _build_docx_bytes() -> bytes:
    xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body>
    <w:p>
      <w:pPr><w:pStyle w:val="Heading1"/></w:pPr>
      <w:r><w:t>章节 purpose</w:t></w:r>
    </w:p>
    <w:p><w:r><w:t>掌握单稳态触发器的参数计算与实测验证。</w:t></w:r></w:p>
    <w:p>
      <w:pPr><w:pStyle w:val="Heading1"/></w:pPr>
      <w:r><w:t>章节 result</w:t></w:r>
    </w:p>
    <w:p><w:r><w:t>实测脉宽 1.12 ms，与理论值偏差 3.3%。</w:t></w:r></w:p>
    <w:tbl>
      <w:tr>
        <w:tc><w:p><w:r><w:t>参数</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>数值</w:t></w:r></w:p></w:tc>
      </w:tr>
      <w:tr>
        <w:tc><w:p><w:r><w:t>Tw</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>1.12 ms</w:t></w:r></w:p></w:tc>
      </w:tr>
    </w:tbl>
  </w:body>
</w:document>"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml", xml)
    return buf.getvalue()


@pytest.fixture(autouse=True)
def _clean_artifacts() -> Iterator[None]:
    parsing_steps.clear_artifacts()
    yield
    parsing_steps.clear_artifacts()


def _patch_runtime(monkeypatch: pytest.MonkeyPatch, db: Session, storage: FakeStorage) -> None:
    @contextmanager
    def _scope() -> Iterator[Session]:
        yield db

    monkeypatch.setattr(imported_parser, "session_scope", _scope)
    monkeypatch.setattr(imported_parser, "_runtime_storage", lambda _settings: storage)
    monkeypatch.setattr(parsing_steps, "session_scope", _scope)
    monkeypatch.setattr(parsing_steps, "_runtime_storage", lambda _settings: storage)


def _seed_file(
    db: Session,
    storage: FakeStorage,
    *,
    owner_user_id: int,
    class_id: int | None,
    category: FileCategory,
    name: str,
    content_type: str,
    body: bytes,
) -> File:
    key = f"uploads/{category.value.lower()}/test/{name}"
    storage.put(key, body, content_type)
    row = File(
        owner_user_id=owner_user_id,
        class_id=class_id,
        category=category,
        visibility=FileVisibility.CLASS if class_id else FileVisibility.PRIVATE,
        status=FileStatus.READY,
        name=name,
        storage_key=key,
        content_type=content_type,
        size_bytes=len(body),
    )
    db.add(row)
    db.commit()
    return row


def test_imported_docx_is_parsed_and_backfills_report_version_content(
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
    make_user,
    make_class,
    make_experiment,
    make_template,
    sent_tasks,
) -> None:
    storage = FakeStorage()
    _patch_runtime(monkeypatch, db, storage)

    teacher = make_user(ROLE_TEACHER, email="t-imp-p@example.edu.cn")
    student = make_user(ROLE_STUDENT, student_no="20261101", email="s-imp-p@example.edu.cn")
    klass = make_class(students=[student], teachers=[teacher])
    experiment = make_experiment(course_id=klass.course_id, class_ids=[klass.id])
    make_template(experiment_id=experiment.id)

    docx_mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    report_file = _seed_file(
        db,
        storage,
        owner_user_id=teacher.id,
        class_id=None,
        category=FileCategory.REPORT,
        name="stu_report.docx",
        content_type=docx_mime,
        body=_build_docx_bytes(),
    )

    actor = CurrentUser(
        user_id=teacher.id, name=teacher.name, role=ROLE_TEACHER, class_ids=(klass.id,)
    )
    service = ReportService(db, storage=storage)
    outcome_imp = service.import_reports(
        actor=actor,
        experiment_id=experiment.id,
        items=[ImportItem(student_no="20261101", file_id=report_file.id)],
    )
    assert outcome_imp.created == 1
    report_id = db.scalar(
        select(Report.id).where(
            Report.experiment_id == experiment.id, Report.student_id == student.id
        )
    )
    assert report_id is not None

    claim = service.claim_parse(report_id=report_id, max_attempts=3)
    assert claim is not None
    assert claim.source is ReportSource.IMPORTED
    assert claim.content == {}

    ctx = ParseContext(
        report_id=claim.report_id,
        version=claim.version,
        source=claim.source,
        content=claim.content,
        file_id=claim.file_id,
        sections=service.sections_of(claim.template_id),
    )
    outcome = parsing.parse(ctx)
    assert outcome.ok is True
    assert outcome.content is not None

    result = service.complete_parse(claim=claim, outcome=outcome, max_attempts=3)
    assert result == "reviewed"

    version_row = db.scalar(
        select(ReportVersion).where(
            ReportVersion.report_id == report_id, ReportVersion.version == claim.version
        )
    )
    assert version_row is not None
    assert "sections" in version_row.content
    assert version_row.content_hash is not None
    sections = version_row.content["sections"]
    assert isinstance(sections, dict)
    assert "掌握单稳态触发器的参数计算与实测验证" in section_plain_text(sections["purpose"])
    assert "实测脉宽 1.12 ms" in section_plain_text(sections["result"])


def test_imported_parser_marks_storage_outage_retryable_and_corrupt_file_permanent(
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
    make_user,
    make_class,
    make_experiment,
    make_template,
    sent_tasks,
) -> None:
    storage = FakeStorage()
    _patch_runtime(monkeypatch, db, storage)

    teacher = make_user(ROLE_TEACHER, email="t-err-p@example.edu.cn")
    student = make_user(ROLE_STUDENT, student_no="20261102", email="s-err-p@example.edu.cn")
    klass = make_class(students=[student], teachers=[teacher])
    experiment = make_experiment(course_id=klass.course_id, class_ids=[klass.id])
    make_template(experiment_id=experiment.id)

    bad_file = _seed_file(
        db,
        storage,
        owner_user_id=teacher.id,
        class_id=None,
        category=FileCategory.REPORT,
        name="broken.pdf",
        content_type="application/pdf",
        body=b"not-really-a-pdf",
    )
    actor = CurrentUser(
        user_id=teacher.id, name=teacher.name, role=ROLE_TEACHER, class_ids=(klass.id,)
    )
    service = ReportService(db, storage=storage)
    service.import_reports(
        actor=actor,
        experiment_id=experiment.id,
        items=[ImportItem(student_no="20261102", file_id=bad_file.id)],
    )
    report_id = db.scalar(
        select(Report.id).where(
            Report.experiment_id == experiment.id, Report.student_id == student.id
        )
    )
    assert report_id is not None

    # 1. 对象存储暂不可用 → retryable=True，回退队列不写异常
    storage.gateway_down = True
    claim1 = service.claim_parse(report_id=report_id, max_attempts=3)
    assert claim1 is not None
    outcome1 = parsing.parse(
        ParseContext(
            report_id=claim1.report_id,
            version=claim1.version,
            source=claim1.source,
            content=claim1.content,
            file_id=claim1.file_id,
            sections=service.sections_of(claim1.template_id),
        )
    )
    assert outcome1.ok is False
    assert outcome1.retryable is True
    assert service.complete_parse(claim=claim1, outcome=outcome1, max_attempts=3) == "deferred"

    # 2. 存储恢复但 PDF 损坏 → retryable=False，落 PARSE_FAILED 异常
    storage.gateway_down = False
    claim2 = service.claim_parse(report_id=report_id, max_attempts=3)
    assert claim2 is not None
    outcome2 = parsing.parse(
        ParseContext(
            report_id=claim2.report_id,
            version=claim2.version,
            source=claim2.source,
            content=claim2.content,
            file_id=claim2.file_id,
            sections=service.sections_of(claim2.template_id),
        )
    )
    assert outcome2.ok is False
    assert outcome2.retryable is False
    assert outcome2.failure == ParseFailure.FILE_UNREADABLE.value
    assert service.complete_parse(claim=claim2, outcome=outcome2, max_attempts=3) == "failed"

    anomaly = db.scalar(select(ReportAnomaly).where(ReportAnomaly.report_id == report_id))
    assert anomaly is not None
    assert anomaly.kind is ReportAnomalyKind.PARSE_FAILED
    assert anomaly.status is AnomalyStatus.OPEN


def test_ai_review_pipeline_material_parse_and_evidence_extract_stages(
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
    make_user,
    make_class,
    make_experiment,
    make_template,
    sent_tasks,
) -> None:
    # 本用例只验 #11 的前两段；#15 上线后进程登记表含 MODEL_CALL/SCORING，
    # 临时换成只留前两段的登记表（monkeypatch 结束自动还原），断言"跑过的恰好是前两段"。
    only_front_stages = {
        stage: fn
        for stage, fn in steps._STEPS.items()
        if stage in {JobStage.MATERIAL_PARSE, JobStage.EVIDENCE_EXTRACT}
    }
    monkeypatch.setattr(steps, "_STEPS", only_front_stages)

    storage = FakeStorage()
    _patch_runtime(monkeypatch, db, storage)

    admin = make_user(ROLE_ADMIN, email="a-step@example.edu.cn")
    teacher = make_user(ROLE_TEACHER, email="t-step@example.edu.cn")
    student = make_user(ROLE_STUDENT, student_no="20261103", email="s-step@example.edu.cn")
    klass = make_class(students=[student], teachers=[teacher])
    experiment = make_experiment(course_id=klass.course_id, class_ids=[klass.id])
    make_template(experiment_id=experiment.id)

    guide_file = _seed_file(
        db,
        storage,
        owner_user_id=teacher.id,
        class_id=klass.id,
        category=FileCategory.MATERIAL,
        name="guide.md",
        content_type="text/markdown",
        body="# 实验要求\n单稳态触发器脉冲宽度公式：\n$$\nT_w = 1.1 R C\n$$\n".encode(),
    )
    db.add(
        ExperimentMaterial(
            experiment_id=experiment.id,
            kind=MaterialKind.GUIDE,
            title="实验指导书",
            file_id=guide_file.id,
            sort_order=1,
        )
    )

    docx_mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    report_file = _seed_file(
        db,
        storage,
        owner_user_id=teacher.id,
        class_id=None,
        category=FileCategory.REPORT,
        name="stu.docx",
        content_type=docx_mime,
        body=_build_docx_bytes(),
    )
    db.commit()

    teacher_actor = CurrentUser(
        user_id=teacher.id, name=teacher.name, role=ROLE_TEACHER, class_ids=(klass.id,)
    )
    r_service = ReportService(db, storage=storage)
    r_service.import_reports(
        actor=teacher_actor,
        experiment_id=experiment.id,
        items=[ImportItem(student_no="20261103", file_id=report_file.id)],
    )
    report_id = db.scalar(
        select(Report.id).where(
            Report.experiment_id == experiment.id, Report.student_id == student.id
        )
    )
    assert report_id is not None
    claim = r_service.claim_parse(report_id=report_id, max_attempts=3)
    assert claim is not None
    outcome = parsing.parse(
        ParseContext(
            report_id=claim.report_id,
            version=claim.version,
            source=claim.source,
            content=claim.content,
            file_id=claim.file_id,
            sections=r_service.sections_of(claim.template_id),
        )
    )
    assert outcome.ok is True
    assert r_service.complete_parse(claim=claim, outcome=outcome, max_attempts=3) == "reviewed"

    job = AiReviewService(db).submit(
        actor=CurrentUser(user_id=admin.id, name=admin.name, role=ROLE_ADMIN),
        report_ids=[report_id],
    )
    item = AiReviewService(db).claim_item(job_id=job.id, item_id=1, max_attempts=3)
    if item is None:
        from app.modules.ai_review.models import AiReviewJobItem

        row = db.scalar(select(AiReviewJobItem).where(AiReviewJobItem.job_id == job.id))
        assert row is not None
        item = AiReviewService(db).claim_item(job_id=job.id, item_id=row.id, max_attempts=3)
    assert item is not None

    seen_stages: list[JobStage] = []
    ctx = steps.StepContext(
        job_id=item.job_id,
        item_id=item.item_id,
        report_id=item.report_id,
        report_version=item.report_version,
        experiment_id=item.experiment_id,
        attempts=item.attempts,
    )
    steps.run_pipeline(ctx, seen_stages.append)
    assert seen_stages == [JobStage.MATERIAL_PARSE, JobStage.EVIDENCE_EXTRACT]

    materials = parsing_steps.parsed_materials_for(item.job_id, item.item_id)
    assert len(materials) == 1
    assert materials[0].document is not None
    assert any(b.kind == "FORMULA" for b in materials[0].document.blocks)

    evidences = parsing_steps.candidate_evidences_for(item.job_id, item.item_id)
    assert len(evidences) >= 3
    assert any(ev.kind == "TABLE" for ev in evidences)
    text_ev = next(ev for ev in evidences if ev.kind == "TEXT" and ev.section_key == "purpose")
    assert text_ev.start_offset is not None and text_ev.end_offset is not None
    assert text_ev.locator and "block_id" in text_ev.locator

    # 对象存储瞬时不可用 → 阶段抛出 StepTransientError
    storage.gateway_down = True
    with pytest.raises(steps.StepTransientError):
        parsing_steps.parse_materials_step(ctx)
    assert StorageUnavailable is not None
