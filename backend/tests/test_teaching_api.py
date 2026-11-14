"""课程、教学班与名册接口测试（issue #7）。"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import ROLE_ADMIN, ROLE_STUDENT, ROLE_TEACHER
from app.db.audit import OperationLog
from app.modules.experiments.models import Experiment, ExperimentClassTarget, ExperimentStatus
from app.modules.files.models import File, FileCategory, FileStatus, FileVisibility
from app.modules.teaching.models import ClassStudent, Course, EnrollmentStatus, TeachingClass


def _make_course(db: Session, code: str = "EE101", name: str = "电路基础") -> Course:
    row = Course(
        code=code,
        name=name,
        academic_year="2026-2027",
        semester=1,
    )
    db.add(row)
    db.commit()
    return row


def test_admin_course_crud_and_uniqueness(db_client, db, make_user, bearer) -> None:
    admin = make_user(ROLE_ADMIN)
    headers = bearer(admin)

    created = db_client.post(
        "/api/v1/teaching/courses",
        json={
            "code": "EE201",
            "name": "模拟电子技术",
            "department": "电子学院",
            "academic_year": "2026-2027",
            "semester": 1,
        },
        headers=headers,
    )
    assert created.status_code == 201
    course = created.json()["data"]
    assert course["code"] == "EE201"
    assert course["status"] == "ACTIVE"

    dup = db_client.post(
        "/api/v1/teaching/courses",
        json={
            "code": "EE201",
            "name": "重复编号",
            "academic_year": "2026-2027",
            "semester": 1,
        },
        headers=headers,
    )
    assert dup.status_code == 409
    assert dup.json()["code"] == "TEACHING_COURSE_CODE_TAKEN"

    patched = db_client.patch(
        f"/api/v1/teaching/courses/{course['id']}",
        json={"department": None, "status": "ARCHIVED"},
        headers=headers,
    )
    assert patched.status_code == 200
    assert patched.json()["data"]["department"] is None
    assert patched.json()["data"]["status"] == "ARCHIVED"

    listed = db_client.get("/api/v1/teaching/courses?status=ARCHIVED", headers=headers)
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()["data"]["items"]] == [course["id"]]

    deleted = db_client.delete(f"/api/v1/teaching/courses/{course['id']}", headers=headers)
    assert deleted.status_code == 204
    assert (
        db_client.get(f"/api/v1/teaching/courses/{course['id']}", headers=headers).status_code
        == 404
    )


def test_course_visibility_and_delete_protection(
    db_client, db, make_user, make_class, bearer
) -> None:
    admin = make_user(ROLE_ADMIN)
    teacher = make_user(ROLE_TEACHER)
    outsider_teacher = make_user(ROLE_TEACHER)
    student = make_user(ROLE_STUDENT)
    klass = make_class(students=[student], teachers=[teacher])
    other_course = _make_course(db, code="EE999", name="他系课程")

    # 教师与学生只能看自己所在课程，越权详情 403
    for actor in (teacher, student):
        r_list = db_client.get("/api/v1/teaching/courses", headers=bearer(actor))
        assert [item["id"] for item in r_list.json()["data"]["items"]] == [klass.course_id]
        r_forbidden = db_client.get(
            f"/api/v1/teaching/courses/{other_course.id}", headers=bearer(actor)
        )
        assert r_forbidden.status_code == 403
        assert r_forbidden.json()["code"] == "AUTH_FORBIDDEN"

    # 非管理员建/改/删课程均 403
    assert (
        db_client.post(
            "/api/v1/teaching/courses",
            json={"code": "EE301", "name": "数电", "academic_year": "2026-2027", "semester": 1},
            headers=bearer(teacher),
        ).status_code
        == 403
    )
    assert (
        db_client.get("/api/v1/teaching/courses", headers=bearer(outsider_teacher)).json()["data"][
            "items"
        ]
        == []
    )

    # 课程下有教学班时不可删除
    blocked = db_client.delete(f"/api/v1/teaching/courses/{klass.course_id}", headers=bearer(admin))
    assert blocked.status_code == 409
    assert blocked.json()["code"] == "TEACHING_COURSE_IN_USE"


def test_class_crud_teachers_and_student_roster_upsert(db_client, db, make_user, bearer) -> None:
    admin = make_user(ROLE_ADMIN)
    teacher_a = make_user(ROLE_TEACHER, name="张老师")
    teacher_b = make_user(ROLE_TEACHER, name="李老师")
    s1 = make_user(ROLE_STUDENT, name="王一", student_no="20260001")
    s2 = make_user(ROLE_STUDENT, name="赵二", student_no="20260002")
    s3 = make_user(ROLE_STUDENT, name="陈三", student_no="20260003")
    course = _make_course(db)

    created = db_client.post(
        "/api/v1/teaching/classes",
        json={
            "course_id": course.id,
            "name": "模电 1 班",
            "teachers": [{"teacher_id": teacher_a.id, "role": "LEAD"}],
        },
        headers=bearer(admin),
    )
    assert created.status_code == 201
    cid = created.json()["data"]["id"]
    assert created.json()["data"]["teachers"][0]["teacher_id"] == teacher_a.id

    # 不能把学生当教师指派
    bad_teacher = db_client.put(
        f"/api/v1/teaching/classes/{cid}/teachers",
        json={"teachers": [{"teacher_id": s1.id, "role": "LEAD"}]},
        headers=bearer(admin),
    )
    assert bad_teacher.status_code == 400
    assert bad_teacher.json()["code"] == "TEACHING_MEMBER_INVALID"

    # 重设任课教师为 teacher_b
    updated_teachers = db_client.put(
        f"/api/v1/teaching/classes/{cid}/teachers",
        json={"teachers": [{"teacher_id": teacher_b.id, "role": "CO_TEACHER"}]},
        headers=bearer(admin),
    )
    assert updated_teachers.status_code == 200
    assert [t["teacher_id"] for t in updated_teachers.json()["data"]] == [teacher_b.id]

    # teacher_b（本班教师）设置学生名单 [s1, s2]，随后改为 [s2, s3] 验证 upsert + REMOVED
    sync1 = db_client.put(
        f"/api/v1/teaching/classes/{cid}/students",
        json={"student_ids": [s1.id, s2.id]},
        headers=bearer(teacher_b),
    )
    assert sync1.status_code == 200
    assert sync1.json()["data"]["added_count"] == 2
    assert sync1.json()["data"]["active_count"] == 2

    sync2 = db_client.put(
        f"/api/v1/teaching/classes/{cid}/students",
        json={"student_ids": [s2.id, s3.id]},
        headers=bearer(teacher_b),
    )
    assert sync2.status_code == 200
    assert sync2.json()["data"]["added_count"] == 1
    assert sync2.json()["data"]["removed_count"] == 1
    assert [item["student_id"] for item in sync2.json()["data"]["students"]] == [s2.id, s3.id]

    removed_row = db.scalar(
        select(ClassStudent).where(ClassStudent.class_id == cid, ClassStudent.student_id == s1.id)
    )
    assert removed_row is not None
    assert removed_row.status is EnrollmentStatus.REMOVED
    assert removed_row.removed_at is not None

    # 已被移除的 teacher_a 失去权限（实时生效），学生读名册同样 403
    assert (
        db_client.get(
            f"/api/v1/teaching/classes/{cid}/students", headers=bearer(teacher_a)
        ).status_code
        == 403
    )
    assert (
        db_client.get(f"/api/v1/teaching/classes/{cid}/students", headers=bearer(s2)).status_code
        == 403
    )

    roster_active = db_client.get(
        f"/api/v1/teaching/classes/{cid}/students", headers=bearer(teacher_b)
    )
    assert roster_active.status_code == 200
    assert [item["student_no"] for item in roster_active.json()["data"]["items"]] == [
        "20260002",
        "20260003",
    ]

    roster_removed = db_client.get(
        f"/api/v1/teaching/classes/{cid}/students?status=REMOVED", headers=bearer(teacher_b)
    )
    assert [item["student_id"] for item in roster_removed.json()["data"]["items"]] == [s1.id]

    actions = list(
        db.scalars(
            select(OperationLog.action)
            .where(OperationLog.target_type == "teaching_class", OperationLog.target_id == cid)
            .order_by(OperationLog.id)
        ).all()
    )
    assert actions == [
        "class.create",
        "class.set_teachers",
        "class.set_students",
        "class.set_students",
    ]


def test_delete_class_blocked_by_active_members_targets_or_files(
    db_client, db, make_user, make_class, bearer
) -> None:
    admin = make_user(ROLE_ADMIN)
    student = make_user(ROLE_STUDENT)
    klass = make_class(students=[student])

    # 1. 有在册学生，拒绝删除
    r1 = db_client.delete(f"/api/v1/teaching/classes/{klass.id}", headers=bearer(admin))
    assert r1.status_code == 409
    assert r1.json()["code"] == "TEACHING_CLASS_HAS_ACTIVE_TASKS"

    # 清空学生后，挂一个实验下发目标，仍拒绝删除
    db_client.put(
        f"/api/v1/teaching/classes/{klass.id}/students",
        json={"student_ids": []},
        headers=bearer(admin),
    )
    exp = Experiment(course_id=klass.course_id, title="实验一", status=ExperimentStatus.PUBLISHED)
    db.add(exp)
    db.flush()
    db.add(ExperimentClassTarget(experiment_id=exp.id, class_id=klass.id))
    db.commit()

    r2 = db_client.delete(f"/api/v1/teaching/classes/{klass.id}", headers=bearer(admin))
    assert r2.status_code == 409
    assert r2.json()["code"] == "TEACHING_CLASS_HAS_ACTIVE_TASKS"

    # 另一空班挂了文件也拒绝；真正空的班才能删
    empty_class = TeachingClass(course_id=klass.course_id, name="空班")
    clean_class = TeachingClass(course_id=klass.course_id, name="可删班")
    db.add_all([empty_class, clean_class])
    db.flush()
    db.add(
        File(
            owner_user_id=admin.id,
            class_id=empty_class.id,
            category=FileCategory.MATERIAL,
            visibility=FileVisibility.CLASS,
            status=FileStatus.READY,
            name="guide.pdf",
            storage_key="uploads/material/test.pdf",
            content_type="application/pdf",
            size_bytes=1024,
        )
    )
    db.commit()

    assert (
        db_client.delete(
            f"/api/v1/teaching/classes/{empty_class.id}", headers=bearer(admin)
        ).status_code
        == 409
    )
    assert (
        db_client.delete(
            f"/api/v1/teaching/classes/{clean_class.id}", headers=bearer(admin)
        ).status_code
        == 204
    )
