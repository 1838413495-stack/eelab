"""实验任务、材料与模板确认/下发接口测试（issue #7）。"""

from __future__ import annotations

from sqlalchemy import select

from app.core.security import ROLE_ADMIN, ROLE_STUDENT, ROLE_TEACHER
from app.modules.experiments.models import ExperimentStatus, ReportTemplate, TemplateStatus
from app.modules.files.models import File, FileCategory, FileStatus, FileVisibility
from app.modules.teaching.models import Course


def _make_file(
    db,
    *,
    owner_user_id: int,
    class_id: int | None,
    category: FileCategory = FileCategory.MATERIAL,
    visibility: FileVisibility = FileVisibility.CLASS,
    status: FileStatus = FileStatus.READY,
    name: str = "实验指导书.pdf",
) -> File:
    row = File(
        owner_user_id=owner_user_id,
        class_id=class_id,
        category=category,
        visibility=visibility,
        status=status,
        name=name,
        storage_key=f"uploads/{category.value.lower()}/{owner_user_id}-{name}",
        content_type="application/pdf",
        size_bytes=4096,
    )
    db.add(row)
    db.commit()
    return row


def test_experiment_lifecycle_materials_template_and_publish(
    db_client, db, make_user, make_class, bearer
) -> None:
    teacher = make_user(ROLE_TEACHER)
    outsider_teacher = make_user(ROLE_TEACHER)
    student = make_user(ROLE_STUDENT)
    other_student = make_user(ROLE_STUDENT)
    klass = make_class(students=[student], teachers=[teacher])
    other_class = make_class(students=[other_student], teachers=[outsider_teacher])

    # 学生与外班教师不能创建实验任务
    assert (
        db_client.post(
            "/api/v1/experiments",
            json={"course_id": klass.course_id, "title": "越权实验"},
            headers=bearer(student),
        ).status_code
        == 403
    )
    assert (
        db_client.post(
            "/api/v1/experiments",
            json={"course_id": klass.course_id, "title": "外班教师创建"},
            headers=bearer(outsider_teacher),
        ).status_code
        == 403
    )

    # 任课教师创建实验（DRAFT）
    created = db_client.post(
        "/api/v1/experiments",
        json={
            "course_id": klass.course_id,
            "title": "单级共射放大电路",
            "summary": "静态工作点与增益测量",
            "max_score": 100,
        },
        headers=bearer(teacher),
    )
    assert created.status_code == 201
    exp = created.json()["data"]
    assert exp["status"] == "DRAFT"
    assert exp["max_score"] == 100.0
    eid = exp["id"]

    # 草案阶段学生看不到
    assert db_client.get(f"/api/v1/experiments/{eid}", headers=bearer(student)).status_code == 403
    assert (
        db_client.get("/api/v1/experiments", headers=bearer(student)).json()["data"]["items"] == []
    )

    # 挂课件：PENDING 文件或非 MATERIAL 类别文件均被拒
    pending_file = _make_file(
        db, owner_user_id=teacher.id, class_id=klass.id, status=FileStatus.PENDING, name="p.pdf"
    )
    wrong_cat = _make_file(
        db,
        owner_user_id=teacher.id,
        class_id=klass.id,
        category=FileCategory.REPORT,
        name="r.pdf",
    )
    ready_file = _make_file(db, owner_user_id=teacher.id, class_id=klass.id, name="guide.pdf")

    assert (
        db_client.post(
            f"/api/v1/experiments/{eid}/materials",
            json={"kind": "GUIDE", "title": "未就绪", "file_id": pending_file.id},
            headers=bearer(teacher),
        ).status_code
        == 409
    )
    bad_cat = db_client.post(
        f"/api/v1/experiments/{eid}/materials",
        json={"kind": "GUIDE", "title": "错类别", "file_id": wrong_cat.id},
        headers=bearer(teacher),
    )
    assert bad_cat.status_code == 400
    assert bad_cat.json()["code"] == "EXPERIMENT_MATERIAL_FILE_INVALID"

    mat_resp = db_client.post(
        f"/api/v1/experiments/{eid}/materials",
        json={"kind": "GUIDE", "title": "实验指导书", "file_id": ready_file.id, "sort_order": 1},
        headers=bearer(teacher),
    )
    assert mat_resp.status_code == 201
    mat = mat_resp.json()["data"]
    assert mat["file_id"] == ready_file.id
    assert mat["file_name"] == "guide.pdf"
    assert mat["size_bytes"] == 4096

    # 未确认模板之前不能下发
    unconfirmed_pub = db_client.post(
        f"/api/v1/experiments/{eid}/publish",
        json={"class_ids": [klass.id]},
        headers=bearer(teacher),
    )
    assert unconfirmed_pub.status_code == 409
    assert unconfirmed_pub.json()["code"] == "EXPERIMENT_TEMPLATE_UNCONFIRMED"

    # 编写并确认模板（两次编辑覆盖同一份 DRAFT，确认后再编辑会产生 v2）
    put_tpl = db_client.put(
        f"/api/v1/experiments/{eid}/template",
        json={
            "name": "模电实验模板",
            "sections": [
                {"key": "purpose", "title": "实验目的", "answer_type": "TEXT", "required": True},
                {
                    "key": "waveform",
                    "title": "示波器波形",
                    "answer_type": "WAVEFORM_IMAGE",
                    "required": True,
                },
            ],
        },
        headers=bearer(teacher),
    )
    assert put_tpl.status_code == 200
    assert put_tpl.json()["data"]["version"] == 1
    assert put_tpl.json()["data"]["status"] == "DRAFT"

    confirmed = db_client.post(
        f"/api/v1/experiments/{eid}/template/confirm", headers=bearer(teacher)
    )
    assert confirmed.status_code == 200
    assert confirmed.json()["data"]["status"] == "CONFIRMED"
    assert confirmed.json()["data"]["confirmed_by"] == teacher.id

    # 下发到外班被拒（400/403）
    bad_class = db_client.post(
        f"/api/v1/experiments/{eid}/publish",
        json={"class_ids": [other_class.id]},
        headers=bearer(teacher),
    )
    assert bad_class.status_code == 400
    assert bad_class.json()["code"] == "EXPERIMENT_PUBLISH_CLASSES_INVALID"

    # 下发到本班成功
    pub = db_client.post(
        f"/api/v1/experiments/{eid}/publish",
        json={"class_ids": [klass.id]},
        headers=bearer(teacher),
    )
    assert pub.status_code == 200
    pub_data = pub.json()["data"]
    assert pub_data["status"] == "PUBLISHED"
    assert pub_data["class_ids"] == [klass.id]
    assert pub_data["active_template_version"] == 1

    # 本班学生可读实验、材料和已确认模板；外班学生 403
    assert db_client.get(f"/api/v1/experiments/{eid}", headers=bearer(student)).status_code == 200
    assert (
        db_client.get(f"/api/v1/experiments/{eid}/materials", headers=bearer(student)).json()[
            "data"
        ]["total"]
        == 1
    )
    assert (
        db_client.get(f"/api/v1/experiments/{eid}/template", headers=bearer(student)).json()[
            "data"
        ]["status"]
        == "CONFIRMED"
    )
    assert (
        db_client.get(f"/api/v1/experiments/{eid}", headers=bearer(other_student)).status_code
        == 403
    )

    # 已发布不能删除，只能关闭/归档
    assert (
        db_client.delete(f"/api/v1/experiments/{eid}", headers=bearer(teacher)).status_code == 409
    )

    # 确认新版模板后旧版本变 SUPERSEDED
    db_client.put(
        f"/api/v1/experiments/{eid}/template",
        json={
            "name": "模电实验模板 v2",
            "sections": [{"key": "purpose", "title": "实验目的", "required": True}],
        },
        headers=bearer(teacher),
    )
    v2 = db_client.post(f"/api/v1/experiments/{eid}/template/confirm", headers=bearer(teacher))
    assert v2.status_code == 200
    assert v2.json()["data"]["version"] == 2
    statuses = {
        row.version: row.status
        for row in db.scalars(
            select(ReportTemplate).where(ReportTemplate.experiment_id == eid)
        ).all()
    }
    assert statuses == {1: TemplateStatus.SUPERSEDED, 2: TemplateStatus.CONFIRMED}

    # 删除材料
    assert (
        db_client.delete(
            f"/api/v1/experiments/{eid}/materials/{mat['id']}", headers=bearer(teacher)
        ).status_code
        == 204
    )


def test_experiment_delete_and_patch_guards(
    db_client, db, make_user, make_class, make_report, bearer
) -> None:
    admin = make_user(ROLE_ADMIN)
    teacher = make_user(ROLE_TEACHER)
    student = make_user(ROLE_STUDENT)
    klass = make_class(students=[student], teachers=[teacher])

    # 普通 DRAFT 可删
    r = db_client.post(
        "/api/v1/experiments",
        json={"course_id": klass.course_id, "title": "可删草案"},
        headers=bearer(teacher),
    )
    draft_id = r.json()["data"]["id"]
    # 不能通过 PATCH 直接跳成 PUBLISHED（必须走 /publish）
    bad_patch = db_client.patch(
        f"/api/v1/experiments/{draft_id}",
        json={"status": "PUBLISHED"},
        headers=bearer(teacher),
    )
    assert bad_patch.status_code == 409
    assert bad_patch.json()["code"] == "EXPERIMENT_STATE_INVALID"
    assert (
        db_client.delete(f"/api/v1/experiments/{draft_id}", headers=bearer(teacher)).status_code
        == 204
    )

    # 带报告的实验（即使状态被调成 DRAFT）也不可删
    other_course = Course(code="EE888", name="数字电路", academic_year="2026-2027", semester=1)
    db.add(other_course)
    db.commit()
    exp2 = db_client.post(
        "/api/v1/experiments",
        json={"course_id": other_course.id, "title": "有报告的实验"},
        headers=bearer(admin),
    ).json()["data"]
    make_report(experiment_id=exp2["id"], student_id=student.id)
    blocked = db_client.delete(f"/api/v1/experiments/{exp2['id']}", headers=bearer(admin))
    assert blocked.status_code == 409
    assert blocked.json()["code"] == "EXPERIMENT_STATE_INVALID"
    assert ExperimentStatus.DRAFT.value == "DRAFT"
