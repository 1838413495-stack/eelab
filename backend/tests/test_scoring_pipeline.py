"""量规评分链路与确定性聚合（issue #15）测试。

三段覆盖：``scoring.py`` 的纯函数（解析/聚合硬约束）、``scoring_steps.py`` 的流水线登记
（MODEL_CALL→SCORING 落库与 supersede）、失败语义（供应商错误→transient/permanent、
契约违约→永久）。队列本身在 ``test_task_queue.py``，这里只跑阶段函数本体。
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.ai import ModelProviderError, ModelRequest, ModelResponse, Usage
from app.core.security import ROLE_STUDENT, ROLE_TEACHER
from app.modules.ai_review import parsing_steps, scoring, scoring_steps, steps
from app.modules.ai_review.evidence_service import EvidenceAnalysisService
from app.modules.ai_review.models import (
    AiEvidence,
    AiResultScore,
    AiReviewJob,
    AiReviewJobItem,
    AiReviewResult,
    AiUncertainty,
    JobItemStatus,
    JobStage,
    JobStatus,
    ResultStatus,
    Rubric,
    RubricDimension,
    RubricStatus,
    RubricVersion,
    RubricVersionStatus,
    ScoreVerdict,
    UncertaintyStatus,
)
from app.modules.ai_review.parsing_steps import CandidateEvidence


class FakeGateway:
    """记录调用并回放固定文本；``error`` 非空时模拟供应商失败。"""

    def __init__(self, content: str = "", error: ModelProviderError | None = None) -> None:
        self.content = content
        self.error = error
        self.requests: list[ModelRequest] = []

    def complete(
        self,
        request: ModelRequest,
        *,
        operation: str,
        actor_user_id: int | None = None,
        validator: Callable[[str], Any] | None = None,
    ) -> ModelResponse:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        if validator is not None:
            validator(self.content)
        return ModelResponse(
            provider="fake", model="fake-score", content=self.content, usage=Usage(1, 1)
        )


def _candidate(index: int, *, kind: str = "TEXT") -> CandidateEvidence:
    return CandidateEvidence(
        source="REPORT",
        kind=kind,
        report_version=1,
        section_key=f"section_{index}",
        file_id=None,
        page=None,
        start_offset=index * 10,
        end_offset=index * 10 + 8,
        locator=None,
        excerpt=f"证据片段 {index}",
    )


def _model_output(
    scores: list[dict[str, Any]],
    *,
    summary: str = "整体完成度良好。",
    uncertainties: list[dict[str, Any]] | None = None,
) -> str:
    return json.dumps(
        {"summary": summary, "scores": scores, "uncertainties": uncertainties or []},
        ensure_ascii=False,
    )


_DIMS = (
    ("principle", "原理掌握", Decimal("40.00"), Decimal("40.00")),
    ("data", "数据完整", Decimal("60.00"), Decimal("60.00")),
)


@pytest.fixture
def review_scene(
    db: Session, make_user, make_class, make_experiment, make_report, make_version
) -> dict[str, Any]:
    """实验 + 生效量规（两维 40/60）+ 已提交报告 + RUNNING 的作业与行。"""
    teacher = make_user(ROLE_TEACHER, email="score-teacher@example.edu.cn")
    student = make_user(ROLE_STUDENT, email="score-student@example.edu.cn")
    klass = make_class(teachers=[teacher], students=[student])
    experiment = make_experiment(course_id=klass.course_id)
    report = make_report(experiment_id=experiment.id, student_id=student.id)
    make_version(report, version=1, kind="SUBMISSION", content={"sections": {"data": "fc=1.59kHz"}})

    rubric = Rubric(
        name="评阅测试量规",
        experiment_id=experiment.id,
        owner_id=teacher.id,
        status=RubricStatus.ACTIVE,
    )
    db.add(rubric)
    db.flush()
    version = RubricVersion(
        rubric_id=rubric.id,
        version=1,
        status=RubricVersionStatus.ACTIVE,
        total_score=Decimal("100.00"),
        confirmed_by=teacher.id,
    )
    db.add(version)
    db.flush()
    for order, (key, name, weight, dim_max) in enumerate(_DIMS):
        db.add(
            RubricDimension(
                rubric_version_id=version.id,
                key=key,
                name=name,
                weight_percent=weight,
                max_score=dim_max,
                sort_order=order,
            )
        )
    job = AiReviewJob(
        experiment_id=experiment.id,
        rubric_version_id=version.id,
        requested_by=teacher.id,
        status=JobStatus.RUNNING,
        stage=JobStage.MODEL_CALL,
        progress=50,
        total=1,
    )
    db.add(job)
    db.flush()
    item = AiReviewJobItem(
        job_id=job.id,
        report_id=report.id,
        report_version=1,
        status=JobItemStatus.RUNNING,
        attempts=1,
    )
    db.add(item)
    db.commit()
    return {
        "teacher": teacher,
        "experiment": experiment,
        "report": report,
        "rubric": rubric,
        "version": version,
        "job": job,
        "item": item,
    }


@pytest.fixture
def scope(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    """把评分阶段用的 ``session_scope`` 接到夹具引擎上（阶段函数自开短会话）。"""
    factory = sessionmaker(bind=db.get_bind(), expire_on_commit=False, autoflush=False)

    @contextmanager
    def _scope() -> Iterator[Session]:
        session = factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    monkeypatch.setattr(scoring_steps, "session_scope", _scope)


@pytest.fixture(autouse=True)
def _clean_caches() -> Iterator[None]:
    parsing_steps.clear_artifacts()
    scoring_steps.clear_scenes()
    yield
    parsing_steps.clear_artifacts()
    scoring_steps.clear_scenes()


def _ctx(scene: dict[str, Any]) -> steps.StepContext:
    return steps.StepContext(
        job_id=scene["job"].id,
        item_id=scene["item"].id,
        report_id=scene["report"].id,
        report_version=1,
        experiment_id=scene["experiment"].id,
        attempts=1,
    )


def _seed_evidence(scene: dict[str, Any], count: int) -> None:
    parsing_steps._EVIDENCE_ARTIFACTS[(scene["job"].id, scene["item"].id)] = tuple(
        _candidate(index) for index in range(count)
    )


def _score_payload(
    key: str,
    *,
    score: float | None,
    confidence: float | None,
    indexes: list[int],
    rationale: str = "完成度尚可。",
    verdict: str = "SUGGEST",
) -> dict[str, Any]:
    return {
        "dimension_key": key,
        "verdict": verdict,
        "score": score,
        "confidence": confidence,
        "rationale": rationale,
        "evidence_indexes": indexes,
    }


def _run_stages(
    scene: dict[str, Any], monkeypatch: pytest.MonkeyPatch, content: str
) -> FakeGateway:
    fake = FakeGateway(content)
    monkeypatch.setattr(scoring_steps, "_runtime_gateway", lambda session: fake)
    ctx = _ctx(scene)
    scoring_steps.call_scoring_model(ctx)
    scoring_steps.persist_scoring_result(ctx)
    return fake


# ------------------------------------------------------------------ 流水线正路


def test_happy_path_persists_scores_evidence_and_total(
    review_scene, scope, db, monkeypatch
) -> None:
    _seed_evidence(review_scene, 3)
    content = _model_output(
        [
            _score_payload(
                "principle", score=32, confidence=0.9, indexes=[0], rationale="原理阐述准确。"
            ),
            _score_payload(
                "data", score=48, confidence=0.8, indexes=[1, 2], rationale="数据完整。"
            ),
        ]
    )

    _run_stages(review_scene, monkeypatch, content)

    result = db.scalar(select(AiReviewResult))
    assert result is not None and result.status == ResultStatus.PENDING_REVIEW
    # 总分由服务端重算：32/40×40 + 48/60×60 = 80.00
    assert result.suggested_total_score == Decimal("80.00")
    assert result.overall_confidence == Decimal("0.8500")

    db.refresh(review_scene["item"])
    assert review_scene["item"].result_id == result.id

    scores = db.scalars(select(AiResultScore).order_by(AiResultScore.id)).all()
    assert [s.verdict for s in scores] == [ScoreVerdict.SUGGEST, ScoreVerdict.SUGGEST]
    assert scores[0].score == Decimal("32.00")

    evidences = db.scalars(select(AiEvidence).order_by(AiEvidence.id)).all()
    # 同一证据被两维度引用时按维度各存一行——#29 按 dimension_id 反查才能跳回原文。
    assert len(evidences) == 3
    assert all(e.report_version == 1 for e in evidences)  # 硬约束 3

    read = EvidenceAnalysisService(db).get_latest_report_result(review_scene["report"].id)
    assert read.suggested_total_score == Decimal("80.00")
    assert [len(dim.evidence_ids) for dim in read.scores] == [1, 2]
    assert read.scores[0].rationale == "原理阐述准确。"


def test_previous_result_is_superseded_on_rerun(review_scene, scope, db, monkeypatch) -> None:
    _seed_evidence(review_scene, 2)
    content = _model_output(
        [
            _score_payload(
                key, score=float(dim_max), confidence=0.95, indexes=[0], rationale="满分表现。"
            )
            for key, _, _, dim_max in _DIMS
        ]
    )
    _run_stages(review_scene, monkeypatch, content)
    first_id = db.scalar(select(AiReviewResult).limit(1))
    assert first_id is not None

    scoring_steps.clear_scenes()
    db.expire_all()
    first_pk = first_id.id
    _run_stages(review_scene, monkeypatch, content)

    db.expire_all()
    statuses = {row.id: row.status for row in db.scalars(select(AiReviewResult)).all()}
    assert statuses[first_pk] == ResultStatus.SUPERSEDED
    read = EvidenceAnalysisService(db).get_latest_report_result(review_scene["report"].id)
    assert read.result_id != first_pk


def test_low_confidence_dimension_is_demoted_not_scored(
    review_scene, scope, db, monkeypatch
) -> None:
    _seed_evidence(review_scene, 2)
    content = _model_output(
        [
            _score_payload(
                "principle", score=30, confidence=0.45, indexes=[0], rationale="勉强像样。"
            ),
            _score_payload("data", score=55, confidence=0.9, indexes=[1], rationale="数据齐。"),
        ]
    )

    _run_stages(review_scene, monkeypatch, content)

    db.expire_all()
    result = db.scalar(select(AiReviewResult).limit(1))
    assert result is not None
    assert result.suggested_total_score is None  # 有维度待人工就不凑总分
    version_id = review_scene["version"].id
    dims = {
        dim.key: dim.id
        for dim in db.scalars(
            select(RubricDimension).where(RubricDimension.rubric_version_id == version_id)
        ).all()
    }
    principle = db.scalar(
        select(AiResultScore).where(AiResultScore.dimension_id == dims["principle"])
    )
    assert principle is not None
    assert principle.verdict == ScoreVerdict.NEEDS_HUMAN_REVIEW
    assert principle.score is None  # 硬约束 1：降为人工复核的分必须清空
    uncertainty = db.scalar(
        select(AiUncertainty).where(AiUncertainty.dimension_id == dims["principle"])
    )
    assert uncertainty is not None
    assert uncertainty.code == "LOW_CONFIDENCE"
    assert uncertainty.status == UncertaintyStatus.UNRESOLVED


def test_rubric_config_can_override_confidence_threshold(
    review_scene, scope, db, monkeypatch
) -> None:
    version = review_scene["version"]
    version.config = {"score_min_confidence": 0.3}
    db.commit()
    _seed_evidence(review_scene, 2)
    content = _model_output(
        [
            _score_payload(
                key,
                score=float(dim_max) / 2,
                confidence=0.4,
                indexes=[0],
                rationale="按阈值 0.3 放行。",
            )
            for key, _, _, dim_max in _DIMS
        ]
    )

    _run_stages(review_scene, monkeypatch, content)

    db.expire_all()
    result = db.scalar(select(AiReviewResult).limit(1))
    assert result is not None
    assert result.suggested_total_score == Decimal("50.00")


def test_empty_evidence_skips_model_and_demotes_everything(
    review_scene, scope, db, monkeypatch
) -> None:
    fake = FakeGateway(_model_output([]))
    monkeypatch.setattr(scoring_steps, "_runtime_gateway", lambda session: fake)
    ctx = _ctx(review_scene)

    scoring_steps.call_scoring_model(ctx)
    scoring_steps.persist_scoring_result(ctx)

    assert fake.requests == []  # 没证据就不烧配额，也不给模型幻觉的机会
    db.expire_all()
    result = db.scalar(select(AiReviewResult).limit(1))
    assert result is not None and result.suggested_total_score is None
    assert len(db.scalars(select(AiResultScore)).all()) == 2
    assert all(
        s.verdict == ScoreVerdict.NEEDS_HUMAN_REVIEW
        for s in db.scalars(select(AiResultScore)).all()
    )
    missing = db.scalars(
        select(AiUncertainty).where(AiUncertainty.code == "EVIDENCE_MISSING")
    ).all()
    assert len(missing) == 2


# ------------------------------------------------------------------ 失败语义


def test_transient_provider_error_is_retryable(review_scene, scope, monkeypatch) -> None:
    _seed_evidence(review_scene, 1)
    fake = FakeGateway(
        error=ModelProviderError(
            "429 too many requests", retryable=True, error_code="AI_PROVIDER_RATE_LIMIT"
        )
    )
    monkeypatch.setattr(scoring_steps, "_runtime_gateway", lambda session: fake)

    with pytest.raises(steps.StepTransientError) as excinfo:
        scoring_steps.call_scoring_model(_ctx(review_scene))
    assert excinfo.value.reason == "AI_PROVIDER_RATE_LIMIT"


def test_permanent_provider_error_keeps_provider_code(review_scene, scope, monkeypatch) -> None:
    _seed_evidence(review_scene, 1)
    fake = FakeGateway(
        error=ModelProviderError("bad key", retryable=False, error_code="AI_PROVIDER_AUTH")
    )
    monkeypatch.setattr(scoring_steps, "_runtime_gateway", lambda session: fake)

    with pytest.raises(steps.StepPermanentError) as excinfo:
        scoring_steps.call_scoring_model(_ctx(review_scene))
    assert excinfo.value.reason == "AI_PROVIDER_AUTH"


def test_unknown_dimension_key_fails_row_permanently(review_scene, scope, db, monkeypatch) -> None:
    _seed_evidence(review_scene, 1)
    content = _model_output(
        [
            _score_payload("principle", score=30, confidence=0.9, indexes=[0], rationale="还行。"),
            _score_payload("data", score=50, confidence=0.9, indexes=[0], rationale="还行。"),
            _score_payload("vibes", score=1, confidence=0.9, indexes=[0], rationale="量规外维度。"),
        ]
    )
    fake = FakeGateway(content)
    monkeypatch.setattr(scoring_steps, "_runtime_gateway", lambda session: fake)
    ctx = _ctx(review_scene)
    scoring_steps.call_scoring_model(ctx)

    with pytest.raises(steps.StepPermanentError) as excinfo:
        scoring_steps.persist_scoring_result(ctx)
    assert excinfo.value.reason == "AI_STRUCTURED_OUTPUT_INVALID"
    db.expire_all()
    assert db.scalars(select(AiReviewResult)).all() == []  # 拒收不许留下半截结果


def test_missing_active_rubric_fails_row(review_scene, db, scope, monkeypatch) -> None:
    review_scene["job"].rubric_version_id = None
    review_scene["version"].status = RubricVersionStatus.DRAFT
    db.commit()
    fake = FakeGateway(_model_output([]))
    monkeypatch.setattr(scoring_steps, "_runtime_gateway", lambda session: fake)

    with pytest.raises(steps.StepPermanentError) as excinfo:
        scoring_steps.call_scoring_model(_ctx(review_scene))
    assert excinfo.value.reason == "AI_RUBRIC_VERSION_MISSING"
    assert fake.requests == []


def test_scoring_without_model_call_fails(review_scene, scope) -> None:
    with pytest.raises(steps.StepPermanentError):
        scoring_steps.persist_scoring_result(_ctx(review_scene))


# ------------------------------------------------------------------ 纯函数


def test_parse_output_accepts_fenced_json_and_rejects_extra_keys() -> None:
    fenced = (
        "```json\n"
        + _model_output(
            [
                _score_payload(
                    "principle",
                    score=None,
                    confidence=None,
                    indexes=[],
                    rationale="电路图无法判读。",
                    verdict="NEEDS_HUMAN_REVIEW",
                )
            ],
            uncertainties=[
                {"code": "UNREADABLE_IMAGE", "reason": "波形图过暗。", "severity": "MEDIUM"}
            ],
        )
        + "\n```"
    )
    output = scoring.parse_scoring_output(fenced)
    assert output.scores[0].verdict == ScoreVerdict.NEEDS_HUMAN_REVIEW
    assert output.uncertainties[0].code == "UNREADABLE_IMAGE"

    with pytest.raises(scoring.ScoringContractError):
        scoring.parse_scoring_output('{"summary":"ok","scores":[],"bogus":1}')
    with pytest.raises(scoring.ScoringContractError):
        scoring.parse_scoring_output("我觉得写得不错！")
    with pytest.raises(scoring.ScoringContractError):
        # verdict/score 配对是 schema 层硬约束（NEHR 不许带分）。
        scoring.parse_scoring_output(
            _model_output(
                [
                    _score_payload(
                        "principle",
                        score=5,
                        confidence=0.2,
                        indexes=[],
                        verdict="NEEDS_HUMAN_REVIEW",
                    )
                ]
            )
        )


def _dims() -> list[scoring.ScoringDimension]:
    return [
        scoring.ScoringDimension(
            id=index + 1,
            key=key,
            name=name,
            description=None,
            weight_percent=weight,
            max_score=dim_max,
            sort_order=index,
        )
        for index, (key, name, weight, dim_max) in enumerate(_DIMS)
    ]


def test_aggregate_derives_max_score_from_weight_when_absent() -> None:
    dims = [
        scoring.ScoringDimension(
            id=1,
            key="principle",
            name="原理",
            description=None,
            weight_percent=Decimal("50.00"),
            max_score=None,  # 推导为 100×50% = 50
            sort_order=0,
        ),
        scoring.ScoringDimension(
            id=2,
            key="data",
            name="数据",
            description=None,
            weight_percent=Decimal("50.00"),
            max_score=Decimal("50.00"),
            sort_order=1,
        ),
    ]
    output = scoring.parse_scoring_output(
        _model_output(
            [
                _score_payload(
                    "principle", score=25, confidence=0.9, indexes=[0], rationale="一半。"
                ),
                _score_payload("data", score=50, confidence=0.9, indexes=[0], rationale="全部。"),
            ]
        )
    )

    aggregation = scoring.aggregate_dimension_scores(
        output,
        dimensions=dims,
        total_score=Decimal("100.00"),
        min_confidence=Decimal("0.6"),
        evidence_count=1,
    )
    # 25/50×50 + 50/50×50 = 75
    assert aggregation.suggested_total_score == Decimal("75.00")


def test_aggregate_demotes_score_without_evidence_and_flags_out_of_range() -> None:
    output = scoring.parse_scoring_output(
        _model_output(
            [
                _score_payload(
                    "principle", score=20, confidence=0.95, indexes=[], rationale="没引证据。"
                ),
                _score_payload(
                    "data", score=99, confidence=0.95, indexes=[0, 7], rationale="越界分。"
                ),
            ]
        )
    )

    aggregation = scoring.aggregate_dimension_scores(
        output,
        dimensions=_dims(),
        total_score=Decimal("100.00"),
        min_confidence=Decimal("0.6"),
        evidence_count=2,
    )
    by_key = {item.dimension.key: item for item in aggregation.outcomes}
    assert by_key["principle"].verdict == ScoreVerdict.NEEDS_HUMAN_REVIEW
    assert any(u.code == "EVIDENCE_MISSING" for u in by_key["principle"].uncertainties)
    assert by_key["data"].verdict == ScoreVerdict.NEEDS_HUMAN_REVIEW
    assert any(u.code == "LOW_CONFIDENCE" for u in by_key["data"].uncertainties)
    assert any("不存在的证据编号" in u.reason for u in by_key["data"].uncertainties)
    assert by_key["data"].evidence_indexes == (0,)
    assert aggregation.suggested_total_score is None


def test_aggregate_missing_dimension_and_auto_criteria_signal() -> None:
    output = scoring.parse_scoring_output(
        _model_output(
            [
                _score_payload(
                    "data",
                    score=None,
                    confidence=None,
                    indexes=[],
                    rationale="判不了。",
                    verdict="NEEDS_HUMAN_REVIEW",
                )
            ]
        )
    )

    aggregation = scoring.aggregate_dimension_scores(
        output,
        dimensions=_dims(),
        total_score=Decimal("100.00"),
        min_confidence=Decimal("0.6"),
        evidence_count=1,
    )
    by_key = {item.dimension.key: item for item in aggregation.outcomes}
    # 模型漏答的维度也要有人工复核的账。
    assert by_key["principle"].verdict == ScoreVerdict.NEEDS_HUMAN_REVIEW
    assert [u.code for u in by_key["principle"].uncertainties] == ["EVIDENCE_MISSING"]
    # 模型判人工但没给原因 → 服务端补 CRITERIA_AMBIGUOUS 让 #16 疑点队列可点。
    assert [u.code for u in by_key["data"].uncertainties] == ["CRITERIA_AMBIGUOUS"]


def test_prompt_carries_dimensions_and_evidence_indices() -> None:
    request = scoring.build_scoring_request(
        total_score=Decimal("100.00"),
        dimensions=_dims(),
        check_items={"principle": [{"name": "公式正确", "severity": "MAJOR"}]},
        evidence_payload=[{"index": 0, "kind": "TEXT", "section_key": "s", "excerpt": "e"}],
        min_confidence=Decimal("0.6"),
    )
    user_content = request.messages[1].content
    assert isinstance(user_content, str)
    assert '"principle"' in user_content
    assert "evidence_indexes" in request.messages[0].content
    assert request.temperature == 0.0
