"""报告接口的 HTTP 契约（issue #9 的提交、导入与版本状态管理）。

状态机本身在 ``test_report_state_machine.py``，导入的批次语义在 ``test_report_import.py``，
解析接缝在 ``test_report_parse.py``。这一层只证明"契约形状"：状态码、信封字段、角色守卫、
分页结构，以及四件只有走 HTTP 才看得到的事——

- **静态路径没被 ``/{report_id}`` 吃掉**：``/anomalies`` 之类必须排在前面，否则它会先撞上
  ``report_id: int`` 变成 422，而前端页面照样能打开，问题只在深层链接上暴露。
- **响应体里前端真正要读的字段在不在**：详情带正文与未处理异常、自动保存带 ``coalesced``、
  版本列表**不**带正文、导入带逐条 ``failed_items``；少一个字段前端就得再开一次请求，
  而这次请求没人会加。
- **请求头也属于契约**：``Idempotency-Key`` 与 ``Retry-After`` 只在 HTTP 这一层存在，
  service 用例覆盖不到它们的装配。
- **哪些状态 HTTP 自己到不了**：``AWAITING_REVIEW`` 由 Worker 写，本层只能把报告摆进去
  再确认按钮接得上；``PARSING`` 同理，不在这层伪造。
"""

from __future__ import annotations

from collections.abc import Callable
from itertools import count
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.response import SUCCESS_CODE
from app.core.security import ROLE_ADMIN, ROLE_STUDENT, ROLE_TEACHER
from app.db.types import utc_now
from app.modules.experiments.models import Experiment
from app.modules.files.models import File, FileCategory, FileStatus, FileVisibility
from app.modules.reports import service as service_module
from app.modules.reports.errors import ImportItemFailure, ReportErrorCode
from app.modules.reports.models import ReportSource, ReportStatus
from app.modules.reports.service import TASK_PROCESS_SUBMISSION

REPORTS = "/api/v1/reports"
IMPORT = f"{REPORTS}/import"
ANOMALIES = f"{REPORTS}/anomalies"
SUCCESS_KEYS = {"code", "message", "data", "request_id"}
REPORT_KEYS = {
    "id",
    "experiment_id",
    "student_id",
    "template_id",
    "title",
    "status",
    "source",
    "latest_version",
    "submitted_version",
    "parse_attempts",
    "submitted_at",
    "returned_at",
    "import_batch_id",
    "updated_at",
    "created_at",
}
#: 详情比列表多出来的就是这两样，多一个都说明有人把正文塞进了翻页。
DETAIL_KEYS = REPORT_KEYS | {"content", "anomalies"}
ANOMALY_KEYS = {
    "id",
    "report_id",
    "kind",
    "status",
    "error_code",
    "note",
    "resolved_at",
    "resolved_by",
    "created_at",
}
VERSION_KEYS = {
    "id",
    "version",
    "kind",
    "content_hash",
    "file_id",
    "created_by",
    "updated_at",
    "created_at",
}
DRAFT_KEYS = {"report_id", "version", "coalesced", "status", "saved_at"}
FILE_SHA = "c" * 64

_file_seq = count(1)

CONTENT: dict[str, Any] = {
    "sections": {
        "purpose": {"text": "实验目的：掌握单稳态触发器的参数计算方法"},
        "result": {"text": "实验结论：实测脉宽与理论值偏差 3.3%"},
    }
}
EDITED: dict[str, Any] = {
    "sections": {
        "purpose": {"text": "实验目的：用示波器观察李萨如图形，并由切点数推算频率比"},
        "result": {"text": "实验结论：频率比为 2:1 时图形稳定"},
    }
}


def _file(db: Session, owner_id: int) -> File:
    """READY 的 REPORT 原件：导入判定要的是元数据行，字节与对象存储无关。"""
    ordinal = next(_file_seq)
    row = File(
        owner_user_id=owner_id,
        category=FileCategory.REPORT,
        visibility=FileVisibility.PRIVATE,
        status=FileStatus.READY,
        name=f"历史报告{ordinal}.docx",
        storage_key=f"reports/api/{ordinal}.docx",
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        size_bytes=20_480,
        sha256=FILE_SHA,
        uploaded_at=utc_now(),
    )
    db.add(row)
    db.commit()
    return row


@pytest.fixture
def scene(
    db: Session,
    make_user: Callable[..., Any],
    make_class: Callable[..., Any],
    make_experiment: Callable[..., Experiment],
    make_template: Callable[..., Any],
    bearer: Callable[..., dict[str, str]],
) -> SimpleNamespace:
    """一位任课教师与两名同班学生，各带一套请求头；实验任务已下发且模板已确认。"""
    students = [make_user(ROLE_STUDENT, email=f"s-api-{i}@example.edu.cn") for i in range(2)]
    teacher = make_user(ROLE_TEACHER, email="t-api@example.edu.cn")
    klass = make_class(teachers=[teacher], students=students)
    experiment = make_experiment(course_id=klass.course_id, class_ids=[klass.id])
    template = make_template(experiment_id=experiment.id)
    return SimpleNamespace(
        db=db,
        students=students,
        teacher=teacher,
        klass=klass,
        course_id=klass.course_id,
        experiment=experiment,
        template=template,
        student_headers=bearer(students[0]),
        other_student_headers=bearer(students[1]),
        teacher_headers=bearer(teacher),
        admin_headers=bearer(make_user(ROLE_ADMIN, email="a-api@example.edu.cn")),
    )


@pytest.fixture
def api(db_client: TestClient, scene: SimpleNamespace) -> tuple[TestClient, SimpleNamespace]:
    """``db_client`` 与 ``scene`` 共用同一条 SQLite 会话，请求与断言看的才是同一份数据。"""
    return db_client, scene


@pytest.fixture
def patch_settings(monkeypatch: pytest.MonkeyPatch) -> Callable[..., Settings]:
    def factory(**overrides: object) -> Settings:
        merged = get_settings().model_copy(update=overrides)
        monkeypatch.setattr(service_module, "get_settings", lambda: merged)
        return merged

    return factory


@pytest.fixture
def fast_autosave(patch_settings: Callable[..., Settings]) -> Settings:
    """放开自动保存的最小间隔。

    合并与快照的用例连着存两三次草稿，而默认 2 秒的闸是真实产品行为（上一条用例专门测它），
    不放开的话这些用例只会拿到 429。
    """
    return patch_settings(report_draft_min_interval_s=0)


def _open(client: TestClient, sc: SimpleNamespace, *, content: dict[str, Any] = CONTENT) -> int:
    """开报告 + 一次自动保存：编辑器进入时的默认形态。"""
    created = client.post(
        REPORTS,
        json={"experiment_id": sc.experiment.id, "title": "单稳态触发器"},
        headers=sc.student_headers,
    )
    assert created.status_code == 201, created.text
    report_id = int(created.json()["data"]["id"])
    saved = client.patch(
        f"{REPORTS}/{report_id}/draft", json={"content": content}, headers=sc.student_headers
    )
    assert saved.status_code == 200, saved.text
    return report_id


def _submit(client: TestClient, sc: SimpleNamespace, report_id: int) -> dict[str, Any]:
    response = client.post(f"{REPORTS}/{report_id}/submit", headers=sc.student_headers)
    assert response.status_code == 200, response.text
    return dict(response.json()["data"])


def _return(client: TestClient, sc: SimpleNamespace, report_id: int) -> None:
    response = client.post(
        f"{REPORTS}/{report_id}/return", json={"note": "补一张图"}, headers=sc.teacher_headers
    )
    assert response.status_code == 200, response.text


# ---------------------------------------------------------------------- 编写与提交


def test_the_editor_flow_over_http(api: tuple[TestClient, SimpleNamespace]) -> None:
    """开报告 → 自动保存 → 提交：三步各自的状态码与 data 形状就是前端依赖的契约。"""
    client, sc = api

    created = client.post(
        REPORTS,
        json={"experiment_id": sc.experiment.id, "title": "单稳态触发器"},
        headers=sc.student_headers,
    )
    assert created.status_code == 201
    report_id = created.json()["data"]["id"]

    draft = client.patch(
        f"{REPORTS}/{report_id}/draft", json={"content": CONTENT}, headers=sc.student_headers
    )
    assert draft.status_code == 200
    assert set(draft.json()) == SUCCESS_KEYS

    detail = client.get(f"{REPORTS}/{report_id}", headers=sc.student_headers)
    assert detail.status_code == 200
    body = detail.json()["data"]
    assert set(body) == DETAIL_KEYS
    assert body["status"] == ReportStatus.DRAFT.value
    assert body["content"] == CONTENT
    assert body["anomalies"] == []

    submitted = _submit(client, sc, report_id)
    assert submitted["status"] == ReportStatus.SUBMITTED.value
    # 提交响应直接带回正文与异常：学生要当场看到"这次被判成重复提交"，而不是等教师来问。
    assert submitted["content"] == CONTENT
    assert submitted["submitted_version"] == submitted["latest_version"] == 2


def test_reopening_a_report_returns_the_same_row(api: tuple[TestClient, SimpleNamespace]) -> None:
    """一人一实验一份：重复"打开报告"返回同一行且仍是 201，刷新页面不该变成一次报错。"""
    client, sc = api

    first = client.post(
        REPORTS, json={"experiment_id": sc.experiment.id}, headers=sc.student_headers
    )
    second = client.post(
        REPORTS, json={"experiment_id": sc.experiment.id}, headers=sc.student_headers
    )

    assert first.status_code == 201
    body = first.json()
    assert set(body) == SUCCESS_KEYS
    assert body["code"] == SUCCESS_CODE
    assert second.json()["data"]["id"] == body["data"]["id"]
    # 标题省略时用任务名，而不是"未命名报告"——学生看到的那一行就是他交上去的那一行。
    assert body["data"]["title"] == sc.experiment.title
    assert body["data"]["source"] == ReportSource.ONLINE.value
    assert body["data"]["template_id"] == sc.template.id


def test_the_create_body_is_validated_before_the_service_runs(
    api: tuple[TestClient, SimpleNamespace],
) -> None:
    client, sc = api

    missing = client.post(REPORTS, json={}, headers=sc.student_headers)
    assert missing.status_code == 422
    assert missing.json()["code"] == "COMMON_VALIDATION_ERROR"
    assert missing.json()["message"] == "请求参数校验失败"
    assert [entry["field"] for entry in missing.json()["details"]["fields"]] == [
        "body.experiment_id"
    ]

    # 长度上限在请求层就拦住，不占一次数据库往返：标题栏是可见输入框，红线要落在它上面。
    long_title = client.post(
        REPORTS,
        json={"experiment_id": sc.experiment.id, "title": "长" * 256},
        headers=sc.student_headers,
    )
    assert long_title.status_code == 422
    assert long_title.json()["details"]["fields"][0]["field"] == "body.title"


def test_submitting_without_content_is_a_business_error_not_a_validation_error(
    api: tuple[TestClient, SimpleNamespace],
) -> None:
    """空正文的请求形状完全正确（422 会说"参数没错"），所以它用 400 + 业务码回话。"""
    client, sc = api
    report_id = client.post(
        REPORTS, json={"experiment_id": sc.experiment.id}, headers=sc.student_headers
    ).json()["data"]["id"]

    response = client.post(f"{REPORTS}/{report_id}/submit", headers=sc.student_headers)

    assert response.status_code == 400
    body = response.json()
    assert body["code"] == ReportErrorCode.CONTENT_EMPTY.value
    assert body["message"] == "报告内容为空，无法提交"
    assert body["details"] == {"report_id": report_id}


def test_autosave_throttles_with_retry_after(api: tuple[TestClient, SimpleNamespace]) -> None:
    """429 而不是 422：请求本身没错，错的是节奏，编辑器据 Retry-After 退避而不是继续按秒敲。"""
    client, sc = api
    report_id = _open(client, sc)

    response = client.patch(
        f"{REPORTS}/{report_id}/draft", json={"content": EDITED}, headers=sc.student_headers
    )

    assert response.status_code == 429
    body = response.json()
    assert body["code"] == "COMMON_RATE_LIMITED"
    assert body["details"]["retry_after"] >= 1
    assert response.headers["retry-after"] == str(body["details"]["retry_after"])


def test_autosave_says_whether_it_coalesced(
    api: tuple[TestClient, SimpleNamespace], fast_autosave: Settings
) -> None:
    """``coalesced`` 让本地历史少一次回读：窗口内原地更新不占新版本号。"""
    client, sc = api
    report_id = _open(client, sc)

    again = client.patch(
        f"{REPORTS}/{report_id}/draft", json={"content": EDITED}, headers=sc.student_headers
    )

    assert again.status_code == 200
    data = again.json()["data"]
    assert set(data) == DRAFT_KEYS
    assert data["coalesced"] is True
    assert data["version"] == 1
    assert data["status"] == ReportStatus.DRAFT.value

    versions = client.get(f"{REPORTS}/{report_id}/versions", headers=sc.student_headers).json()[
        "data"
    ]
    assert versions["total"] == 1


def test_draft_content_must_be_an_object(api: tuple[TestClient, SimpleNamespace]) -> None:
    """422 的字段路径带 ``body.`` 前缀：前端要能把红线落回具体输入框。"""
    client, sc = api
    report_id = _open(client, sc)

    response = client.patch(
        f"{REPORTS}/{report_id}/draft", json={"content": "两段话"}, headers=sc.student_headers
    )

    assert response.status_code == 422
    assert response.json()["details"]["fields"][0]["field"] == "body.content"


def test_second_submit_answers_with_the_frozen_message(
    api: tuple[TestClient, SimpleNamespace],
) -> None:
    """契约冻结的那句"先撤回"必须来自接口，而不是前端自己拼：文案在 #20 之后是共享资产。"""
    client, sc = api
    report_id = _open(client, sc)
    _submit(client, sc, report_id)

    response = client.post(f"{REPORTS}/{report_id}/submit", headers=sc.student_headers)

    assert response.status_code == 409
    body = response.json()
    assert body["code"] == ReportErrorCode.ALREADY_SUBMITTED.value
    assert body["message"] == "该报告已提交，如需修改请先撤回"
    assert body["details"]["status"] == ReportStatus.SUBMITTED.value
    assert body["details"]["submitted_at"]


def test_submit_idempotency_key_replays_the_first_submission(
    api: tuple[TestClient, SimpleNamespace], fast_autosave: Settings
) -> None:
    """网络重试交的是同一个键：第二次拿回第一次的结果，版本链不因此多一版。"""
    client, sc = api
    report_id = _open(client, sc)
    headers = {**sc.student_headers, "Idempotency-Key": "api-submit-0001"}

    first = client.post(f"{REPORTS}/{report_id}/submit", headers=headers)
    # 键代表"这一次提交动作"，客户端改了正文再复用同一个键仍然是那次重试的回放。
    client.patch(
        f"{REPORTS}/{report_id}/draft", json={"content": EDITED}, headers=sc.student_headers
    )
    replay = client.post(f"{REPORTS}/{report_id}/submit", headers=headers)

    assert first.status_code == replay.status_code == 200
    assert replay.json()["data"] == first.json()["data"]

    versions = client.get(f"{REPORTS}/{report_id}/versions", headers=sc.student_headers).json()[
        "data"
    ]
    assert [row["version"] for row in versions["items"]] == [2, 1]


def test_withdraw_then_rollback_then_resubmit(api: tuple[TestClient, SimpleNamespace]) -> None:
    """撤回与回滚都是学生自己的动作，回滚产生新版本而不是删历史。"""
    client, sc = api
    report_id = _open(client, sc)
    _submit(client, sc, report_id)
    _return(client, sc, report_id)

    withdrawn = client.post(f"{REPORTS}/{report_id}/withdraw", headers=sc.student_headers)
    assert withdrawn.json()["data"]["status"] == ReportStatus.WITHDRAWN.value

    rolled = client.post(
        f"{REPORTS}/{report_id}/rollback", json={"to_version": 1}, headers=sc.student_headers
    )
    assert rolled.status_code == 200
    assert rolled.json()["data"]["latest_version"] == 3

    # 回滚只在可编辑状态下有意义，所以"版本不存在"要赶在状态闸之后才问得到。
    missing = client.post(
        f"{REPORTS}/{report_id}/rollback", json={"to_version": 99}, headers=sc.student_headers
    )
    assert missing.status_code == 404
    assert missing.json()["code"] == ReportErrorCode.VERSION_NOT_FOUND.value

    resubmitted = client.post(f"{REPORTS}/{report_id}/submit", headers=sc.student_headers)
    assert resubmitted.json()["data"]["status"] == ReportStatus.SUBMITTED.value

    kinds = client.get(f"{REPORTS}/{report_id}/versions", headers=sc.student_headers).json()["data"]
    assert [row["kind"] for row in kinds["items"]] == [
        "SUBMISSION",
        "ROLLBACK",
        "SUBMISSION",
        "DRAFT",
    ]


# ---------------------------------------------------------------------- 教师侧动作


def test_reparse_is_202_and_requeues(
    api: tuple[TestClient, SimpleNamespace], sent_tasks: list[tuple[str, tuple[object, ...]]]
) -> None:
    """202 与 #10 的受理同理：返回时什么都还没算，进度看详情接口的状态与异常。"""
    client, sc = api
    report_id = _open(client, sc)
    _submit(client, sc, report_id)
    sent_tasks.clear()

    response = client.post(f"{REPORTS}/{report_id}/reparse", headers=sc.teacher_headers)

    assert response.status_code == 202
    assert set(response.json()["data"]) == REPORT_KEYS
    assert response.json()["data"]["status"] == ReportStatus.SUBMITTED.value
    assert sent_tasks == [(TASK_PROCESS_SUBMISSION, (report_id,))]


def test_confirm_waits_for_the_worker(api: tuple[TestClient, SimpleNamespace]) -> None:
    """确认只对"待复核"开放：还没解析完就点确认，确认的是一个还没有结论的报告。"""
    client, sc = api
    report_id = _open(client, sc)
    _submit(client, sc, report_id)

    too_early = client.post(f"{REPORTS}/{report_id}/confirm", headers=sc.teacher_headers)
    assert too_early.status_code == 409
    assert too_early.json()["code"] == ReportErrorCode.STATE_INVALID.value
    assert too_early.json()["details"] == {
        "report_id": report_id,
        "status": ReportStatus.SUBMITTED.value,
        "action": "confirm",
    }

    returned = client.post(
        f"{REPORTS}/{report_id}/return", json={"note": None}, headers=sc.teacher_headers
    )
    assert returned.json()["data"]["status"] == ReportStatus.RETURNED.value
    assert returned.json()["data"]["returned_at"]


def test_confirm_moves_a_report_that_the_worker_already_finished(
    api: tuple[TestClient, SimpleNamespace],
    make_report: Callable[..., Any],
) -> None:
    """``AWAITING_REVIEW`` 只有 Worker 写得出来，本用例把它直接摆进库里再走按钮。

    状态推进本身在 ``test_report_state_machine.py`` 覆盖，这里要的是路由装配：确认之后
    ``ReportOut`` 的形状与状态值对得上 #20 的复核页。
    """
    client, sc = api
    report = make_report(
        experiment_id=sc.experiment.id,
        student_id=sc.students[0].id,
        status=ReportStatus.AWAITING_REVIEW,
    )

    confirmed = client.post(f"{REPORTS}/{report.id}/confirm", headers=sc.teacher_headers)

    assert confirmed.status_code == 200
    body = confirmed.json()["data"]
    assert set(body) == REPORT_KEYS
    assert body["status"] == ReportStatus.CONFIRMED.value

    again = client.post(f"{REPORTS}/{report.id}/confirm", headers=sc.teacher_headers)
    assert again.status_code == 409


# ---------------------------------------------------------------------- 角色与范围


def test_anonymous_and_wrong_role_are_separated(api: tuple[TestClient, SimpleNamespace]) -> None:
    """401 与 403 分得开：没登录与"登录了但这个动作不归你管"是两件事。"""
    client, sc = api
    report_id = _open(client, sc)

    assert client.get(f"{REPORTS}/{report_id}").status_code == 401
    assert client.post(f"{REPORTS}/{report_id}/confirm").status_code == 401

    student_return = client.post(
        f"{REPORTS}/{report_id}/return", json={"note": None}, headers=sc.student_headers
    )
    assert student_return.status_code == 403
    assert student_return.json()["code"] == "AUTH_FORBIDDEN"
    assert student_return.json()["details"] == {
        "role": "STUDENT",
        "required": ["TEACHER", "ADMIN"],
    }

    student_anomalies = client.get(ANOMALIES, headers=sc.student_headers)
    assert student_anomalies.status_code == 403

    student_import = client.post(
        IMPORT,
        json={
            "experiment_id": sc.experiment.id,
            "items": [
                {"student_no": sc.students[0].student_no, "file_id": _file(sc.db, sc.teacher.id).id}
            ],
        },
        headers=sc.student_headers,
    )
    assert student_import.status_code == 403


def test_a_student_cannot_read_a_classmate_report(api: tuple[TestClient, SimpleNamespace]) -> None:
    """归属判定在 service 里，路由只给角色：学生之间互相看得见就等于把成绩提前泄露。"""
    client, sc = api
    report_id = _open(client, sc)

    for path in (
        f"{REPORTS}/{report_id}",
        f"{REPORTS}/{report_id}/versions",
        f"{REPORTS}/{report_id}/versions/1",
        f"{REPORTS}/{report_id}/events",
    ):
        response = client.get(path, headers=sc.other_student_headers)
        assert response.status_code == 403, path
        assert response.json()["details"] == {"report_id": report_id}, path


def test_the_list_is_scoped_by_role(api: tuple[TestClient, SimpleNamespace]) -> None:
    """学生看自己的、教师看下发班级名单内的、管理员看全部——同一条 URL，三种结果。"""
    client, sc = api
    mine = _open(client, sc)
    _submit(client, sc, mine)
    classmate = client.post(
        REPORTS, json={"experiment_id": sc.experiment.id}, headers=sc.other_student_headers
    ).json()["data"]["id"]

    student_rows = client.get(REPORTS, headers=sc.student_headers).json()["data"]
    teacher_rows = client.get(REPORTS, headers=sc.teacher_headers).json()["data"]
    admin_rows = client.get(REPORTS, headers=sc.admin_headers).json()["data"]

    assert [row["id"] for row in student_rows["items"]] == [mine]
    assert {row["id"] for row in teacher_rows["items"]} == {mine, classmate}
    assert admin_rows["total"] == teacher_rows["total"] == 2
    # 翻页元数据在 data 里，不在信封顶层：#20 的分页组件只认这一处。
    assert set(student_rows) == {"items", "total", "page", "page_size"}


def test_status_and_source_filters_are_query_params(
    api: tuple[TestClient, SimpleNamespace],
) -> None:
    client, sc = api
    report_id = _open(client, sc)
    _submit(client, sc, report_id)

    submitted = client.get(
        REPORTS, params={"status": "SUBMITTED"}, headers=sc.student_headers
    ).json()["data"]
    parsing_rows = client.get(
        REPORTS, params={"status": "PARSING"}, headers=sc.student_headers
    ).json()["data"]
    imported = client.get(
        REPORTS, params={"source": "IMPORTED"}, headers=sc.student_headers
    ).json()["data"]

    assert [row["id"] for row in submitted["items"]] == [report_id]
    assert parsing_rows["items"] == []
    assert imported["items"] == []

    bogus = client.get(REPORTS, params={"status": "WRITTEN"}, headers=sc.student_headers)
    assert bogus.status_code == 422
    assert bogus.json()["details"]["fields"][0]["field"] == "query.status"


def test_bad_page_params_are_rejected(api: tuple[TestClient, SimpleNamespace]) -> None:
    """分页参数走 ``ge/le`` 而不是静默截断：0 与一百万都必须是请求错误。"""
    client, sc = api

    for params in ({"page": 0}, {"page_size": 0}, {"page_size": 101}):
        response = client.get(REPORTS, params=params, headers=sc.student_headers)
        assert response.status_code == 422, params
        assert response.json()["details"]["fields"][0]["field"].startswith("query."), params


# ---------------------------------------------------------------------- 静态路径


def test_static_collection_paths_are_not_shadowed_by_the_id_route(
    api: tuple[TestClient, SimpleNamespace],
) -> None:
    """``/anomalies``、``/roster-gaps``、``/import/batches`` 必须排在 ``/{report_id}`` 之前。

    顺序放错的话这三条变成 ``report_id: int`` 的 422，报告列表页能打开但"异常队列"点不开，
    是最容易漏到集成阶段才暴露的那类错误。
    """
    client, sc = api
    report_id = _open(client, sc)
    _submit(client, sc, report_id)

    for path, params in (
        (ANOMALIES, {}),
        (f"{REPORTS}/roster-gaps", {"experiment_id": sc.experiment.id}),
        (f"{REPORTS}/import/batches/1", {}),
    ):
        response = client.get(path, params=params, headers=sc.teacher_headers)
        assert response.status_code != 422, path

    # 数字路径仍然按 ID 解析，非数字才吃 422。
    assert client.get(f"{REPORTS}/abc", headers=sc.student_headers).status_code == 422
    assert client.get(f"{REPORTS}/{report_id}", headers=sc.student_headers).status_code == 200


# ---------------------------------------------------------------------- 异常视图


def test_duplicate_submission_shows_up_in_the_anomaly_queue(
    api: tuple[TestClient, SimpleNamespace],
) -> None:
    """异常叠在状态之上：``status`` 仍然是已提交，前端筛异常用 ``has_anomaly`` 而不是猜状态值。"""
    client, sc = api
    report_id = _open(client, sc)
    _submit(client, sc, report_id)
    _return(client, sc, report_id)
    _submit(client, sc, report_id)

    flagged = client.get(REPORTS, params={"has_anomaly": True}, headers=sc.teacher_headers).json()[
        "data"
    ]
    rows = client.get(ANOMALIES, headers=sc.teacher_headers).json()["data"]

    assert [row["id"] for row in flagged["items"]] == [report_id]
    assert rows["total"] == 1
    anomaly = rows["items"][0]
    assert set(anomaly) == ANOMALY_KEYS
    assert anomaly["kind"] == "DUPLICATE_SUBMISSION"
    assert anomaly["status"] == "OPEN"
    # 重复提交没有 error_code：它不是失败，只是一个需要人看一眼的标记。
    assert anomaly["error_code"] is None
    assert anomaly["note"]

    detail = client.get(f"{REPORTS}/{report_id}", headers=sc.student_headers).json()["data"]
    assert [row["kind"] for row in detail["anomalies"]] == ["DUPLICATE_SUBMISSION"]

    resolved = client.post(
        f"{ANOMALIES}/{anomaly['id']}/resolve",
        json={"note": "两次同一份"},
        headers=sc.teacher_headers,
    )
    assert resolved.status_code == 200
    body = resolved.json()["data"]
    assert body["status"] == "RESOLVED"
    assert body["resolved_by"] == sc.teacher.id
    assert body["note"] == "两次同一份"

    assert (
        client.get(ANOMALIES, params={"status": "OPEN"}, headers=sc.teacher_headers).json()["data"][
            "items"
        ]
        == []
    )
    assert (
        client.get(f"{REPORTS}/{report_id}", headers=sc.student_headers).json()["data"]["anomalies"]
        == []
    )
    # 省略 status 看全部历史：处理记录本身要查得回来，否则"处理过"这件事只活在审计里。
    assert client.get(ANOMALIES, headers=sc.teacher_headers).json()["data"]["total"] == 1


def test_the_anomaly_list_filters(api: tuple[TestClient, SimpleNamespace]) -> None:
    client, sc = api
    report_id = _open(client, sc)
    _submit(client, sc, report_id)
    _return(client, sc, report_id)
    _submit(client, sc, report_id)

    by_kind = client.get(
        ANOMALIES, params={"kind": "PARSE_FAILED"}, headers=sc.teacher_headers
    ).json()["data"]
    by_report = client.get(
        ANOMALIES, params={"report_id": report_id}, headers=sc.teacher_headers
    ).json()["data"]
    by_experiment = client.get(
        ANOMALIES, params={"experiment_id": sc.experiment.id}, headers=sc.teacher_headers
    ).json()["data"]

    assert by_kind["items"] == []
    assert [row["report_id"] for row in by_report["items"]] == [report_id]
    assert by_experiment["total"] == 1

    bogus = client.get(ANOMALIES, params={"kind": "NOT_A_KIND"}, headers=sc.teacher_headers)
    assert bogus.status_code == 422
    assert bogus.json()["details"]["fields"][0]["field"] == "query.kind"

    unknown = client.post(
        f"{ANOMALIES}/999999/resolve", json={"note": None}, headers=sc.teacher_headers
    )
    assert unknown.status_code == 404
    assert unknown.json()["code"] == ReportErrorCode.ANOMALY_NOT_FOUND.value


# ---------------------------------------------------------------------- 导入与名单


def test_import_is_200_even_when_a_student_does_not_match(
    api: tuple[TestClient, SimpleNamespace],
) -> None:
    """部分失败用 200 + ``data.failed_items``（规范第 4 节）。

    一份对不上学号不该挡住房间里另外四十份。
    """
    client, sc = api
    good = _file(sc.db, sc.teacher.id)

    response = client.post(
        IMPORT,
        json={
            "experiment_id": sc.experiment.id,
            "items": [
                {
                    "student_no": sc.students[0].student_no,
                    "file_id": good.id,
                    "submitted_at": "2024-03-18T09:30:00Z",
                },
                {"student_no": "S999999", "file_id": good.id},
            ],
        },
        headers=sc.teacher_headers,
    )

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert (data["total"], data["created"], data["failed"]) == (2, 1, 1)
    assert data["replayed"] is False
    assert [item["error_code"] for item in data["failed_items"]] == [
        ImportItemFailure.STUDENT_NOT_FOUND.value
    ]
    assert data["failed_items"][0]["reason"]
    assert set(data["failed_items"][0]) == {"student_no", "file_id", "error_code", "reason"}

    batch = client.get(f"{IMPORT}/batches/{data['batch_id']}", headers=sc.teacher_headers).json()[
        "data"
    ]
    assert [row["outcome"] for row in batch["items"]] == ["CREATED", "FAILED"]
    assert batch["items"][0]["report_id"] is not None

    # 原始时间戳由条目带入，不是"导入的那一刻"；正文要等 #11 解析，现在只能是空对象。
    imported = client.get(
        f"{REPORTS}/{batch['items'][0]['report_id']}", headers=sc.teacher_headers
    ).json()["data"]
    assert imported["source"] == ReportSource.IMPORTED.value
    assert imported["status"] == ReportStatus.SUBMITTED.value
    assert imported["submitted_at"].startswith("2024-03-18T09:30:00")
    assert imported["import_batch_id"] == batch["id"]
    assert imported["content"] == {}


def test_import_idempotency_key_replays_the_same_result(
    api: tuple[TestClient, SimpleNamespace],
) -> None:
    client, sc = api
    original = _file(sc.db, sc.teacher.id)
    payload = {
        "experiment_id": sc.experiment.id,
        "items": [{"student_no": sc.students[0].student_no, "file_id": original.id}],
    }
    headers = {**sc.teacher_headers, "Idempotency-Key": "api-import-0001"}

    first = client.post(IMPORT, json=payload, headers=headers)
    replay = client.post(IMPORT, json=payload, headers=headers)

    assert first.status_code == 200
    assert replay.json()["data"]["batch_id"] == first.json()["data"]["batch_id"]
    assert replay.json()["data"]["replayed"] is True


def test_import_rejects_an_empty_item_list_and_a_broken_file(
    api: tuple[TestClient, SimpleNamespace],
) -> None:
    """``items`` 至少一条是请求形状问题（422）；文件不可用是参数拼错（整批拒）。"""
    client, sc = api

    empty = client.post(
        IMPORT,
        json={"experiment_id": sc.experiment.id, "items": []},
        headers=sc.teacher_headers,
    )
    assert empty.status_code == 422
    assert empty.json()["details"]["fields"][0]["field"] == "body.items"

    broken = client.post(
        IMPORT,
        json={
            "experiment_id": sc.experiment.id,
            "items": [{"student_no": sc.students[0].student_no, "file_id": 999_999}],
        },
        headers=sc.teacher_headers,
    )
    assert broken.status_code == 400
    assert broken.json()["code"] == ReportErrorCode.IMPORT_FAILED.value
    assert [entry["file_id"] for entry in broken.json()["details"]["files"]] == [999_999]
    # 被整批拒掉的请求不留痕迹：否则重传会变成"回放上次那条记错 file_id 的批次"。
    assert client.get(f"{IMPORT}/batches/1", headers=sc.teacher_headers).status_code == 404


def test_roster_gaps_requires_the_experiment_and_a_login(
    api: tuple[TestClient, SimpleNamespace],
) -> None:
    """未提交不落一张表：名单减状态现算，所以它必须指名是哪个实验任务。"""
    client, sc = api
    report_id = _open(client, sc)
    _submit(client, sc, report_id)

    missing = client.get(REPORTS + "/roster-gaps", headers=sc.teacher_headers)
    assert missing.status_code == 422
    assert missing.json()["details"]["fields"][0]["field"] == "query.experiment_id"

    rows = client.get(
        f"{REPORTS}/roster-gaps",
        params={"experiment_id": sc.experiment.id},
        headers=sc.teacher_headers,
    ).json()["data"]
    assert set(rows["items"][0]) == {
        "student_id",
        "name",
        "student_no",
        "report_id",
        "report_status",
    }
    assert [row["student_id"] for row in rows["items"]] == [sc.students[1].id]
    assert rows["items"][0]["student_no"] == sc.students[1].student_no

    outsider = client.get(
        f"{REPORTS}/roster-gaps",
        params={"experiment_id": sc.experiment.id},
        headers={"Authorization": "Bearer not-a-token"},
    )
    assert outsider.status_code == 401


# ---------------------------------------------------------------------- 读侧


def test_version_history_replays_the_body_as_submitted(
    api: tuple[TestClient, SimpleNamespace], fast_autosave: Settings
) -> None:
    """验收项"提交那一刻的正文可回放"：之后改出来的新版不能顶掉提交快照。"""
    client, sc = api
    report_id = _open(client, sc)
    _submit(client, sc, report_id)
    _return(client, sc, report_id)
    saved = client.patch(
        f"{REPORTS}/{report_id}/draft",
        json={"content": EDITED},
        headers=sc.student_headers,
    ).json()["data"]

    versions = client.get(
        f"{REPORTS}/{report_id}/versions", params={"page_size": 10}, headers=sc.student_headers
    ).json()["data"]
    pinned = client.get(f"{REPORTS}/{report_id}/versions/2", headers=sc.student_headers).json()[
        "data"
    ]

    assert [row["version"] for row in versions["items"]] == [3, 2, 1]
    assert versions["total"] == 3
    assert pinned["content"] == CONTENT
    assert pinned["kind"] == "SUBMISSION"
    assert saved["version"] == 3

    missing = client.get(f"{REPORTS}/{report_id}/versions/99", headers=sc.student_headers)
    assert missing.status_code == 404
    assert missing.json()["code"] == ReportErrorCode.VERSION_NOT_FOUND.value
    assert missing.json()["details"] == {"report_id": report_id, "version": 99}


def test_the_version_list_carries_no_bodies(
    api: tuple[TestClient, SimpleNamespace], fast_autosave: Settings
) -> None:
    """翻页不拖 JSON：正文只在版本详情一个入口给，否则一次历史翻页要搬几十份全文。"""
    client, sc = api
    report_id = _open(client, sc)
    _submit(client, sc, report_id)
    client.patch(
        f"{REPORTS}/{report_id}/draft", json={"content": EDITED}, headers=sc.student_headers
    )
    _return(client, sc, report_id)

    rows = client.get(f"{REPORTS}/{report_id}/versions", headers=sc.student_headers).json()["data"][
        "items"
    ]
    assert all(set(row) == VERSION_KEYS for row in rows), rows

    current = client.get(f"{REPORTS}/{report_id}/versions/1", headers=sc.student_headers).json()[
        "data"
    ]
    assert set(current) == VERSION_KEYS | {"content"}
    assert current["content"] == CONTENT


def test_events_are_the_audit_trail_newest_first(api: tuple[TestClient, SimpleNamespace]) -> None:
    """验收项"状态流转全程可追溯"的读侧：谁在什么时候做的动作，逐行带 ``request_id``。

    Worker 写的行 ``actor_user_id`` 为空，那条口径在 ``test_report_parse.py`` 里对着审计表断言。
    """
    client, sc = api
    report_id = _open(client, sc)
    _submit(client, sc, report_id)

    rows = client.get(f"{REPORTS}/{report_id}/events", headers=sc.student_headers).json()["data"]
    assert rows["total"] == 2
    assert [row["action"] for row in rows["items"]] == ["report.submit", "report.create"]
    assert all(row["actor_user_id"] == sc.students[0].id for row in rows["items"])
    assert set(rows["items"][0]) == {
        "id",
        "action",
        "actor_user_id",
        "actor_role",
        "request_id",
        "detail",
        "created_at",
    }
    assert rows["items"][0]["request_id"]
    assert rows["items"][0]["detail"]["version"] == 2


def test_unknown_report_is_named_by_id(api: tuple[TestClient, SimpleNamespace]) -> None:
    client, sc = api

    response = client.get(f"{REPORTS}/999999", headers=sc.admin_headers)

    assert response.status_code == 404
    assert response.json()["code"] == ReportErrorCode.NOT_FOUND.value
    assert response.json()["details"] == {"report_id": 999_999}
