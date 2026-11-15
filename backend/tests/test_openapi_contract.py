from __future__ import annotations

import json
from pathlib import Path

from app.core.config import Settings
from app.main import create_app

SNAPSHOT_PATH = Path(__file__).resolve().parents[2] / "docs" / "api" / "openapi.json"
EXPECTED_PATHS = {
    # #4 的底座契约
    "/api/v1/meta",
    "/healthz",
    "/readyz",
    # #6：登录会话 + 用户档案/角色，前端路由守卫与按钮级控制的依据
    "/api/v1/auth/login",
    "/api/v1/auth/logout",
    "/api/v1/auth/me",
    "/api/v1/users",
    "/api/v1/users/{user_id}",
    "/api/v1/users/{user_id}/role",
    # #7：课程、教学班与实验任务管理
    "/api/v1/teaching/courses",
    "/api/v1/teaching/courses/{course_id}",
    "/api/v1/teaching/classes",
    "/api/v1/teaching/classes/{class_id}",
    "/api/v1/teaching/classes/{class_id}/teachers",
    "/api/v1/teaching/classes/{class_id}/students",
    "/api/v1/experiments",
    "/api/v1/experiments/{experiment_id}",
    "/api/v1/experiments/{experiment_id}/materials",
    "/api/v1/experiments/{experiment_id}/materials/{material_id}",
    "/api/v1/experiments/{experiment_id}/publish",
    # #10：批量评阅任务的受理、状态查询、SSE 进度流与中断恢复
    "/api/v1/ai-reviews/jobs",
    "/api/v1/ai-reviews/jobs/{job_id}",
    "/api/v1/ai-reviews/jobs/{job_id}/events",
    "/api/v1/ai-reviews/jobs/{job_id}/resume",
    # #8：上传策略（直传/代理两种模式共用同一组入口）与签名取用地址
    "/api/v1/files/uploads",
    "/api/v1/files/uploads/{upload_id}",
    "/api/v1/files/uploads/{upload_id}/complete",
    "/api/v1/files/{file_id}/download-url",
    "/api/v1/files/{file_id}/preview-url",
    # #9：报告编写与提交、教师侧状态推进、导入与集中视图、版本与轨迹
    "/api/v1/reports",
    "/api/v1/reports/{report_id}",
    "/api/v1/reports/{report_id}/draft",
    "/api/v1/reports/{report_id}/submit",
    "/api/v1/reports/{report_id}/withdraw",
    "/api/v1/reports/{report_id}/rollback",
    "/api/v1/reports/{report_id}/return",
    "/api/v1/reports/{report_id}/confirm",
    "/api/v1/reports/{report_id}/reparse",
    "/api/v1/reports/{report_id}/versions",
    "/api/v1/reports/{report_id}/versions/{version}",
    "/api/v1/reports/{report_id}/events",
    "/api/v1/reports/import",
    "/api/v1/reports/import/batches/{batch_id}",
    "/api/v1/reports/anomalies",
    "/api/v1/reports/anomalies/{anomaly_id}/resolve",
    "/api/v1/reports/roster-gaps",
    # #13：实验任务理解与报告模板草案
    "/api/v1/experiments/{experiment_id}/template-drafts",
    "/api/v1/experiments/{experiment_id}/template-drafts/jobs/{job_id}",
    "/api/v1/experiments/{experiment_id}/template-drafts/confirm",
    "/api/v1/experiments/{experiment_id}/template",
    "/api/v1/experiments/{experiment_id}/template/confirm",
    # #14：固定报告版本的多模态证据分析与数值核验
    "/api/v1/ai-reviews/reports/{report_id}/evidence-jobs",
    "/api/v1/ai-reviews/reports/{report_id}/result",
    "/api/v1/ai-reviews/reports/{report_id}/evidence",
    "/api/v1/ai-reviews/reports/{report_id}/uncertainties",
    # #15：动态量规 CRUD、版本管理与确认（教师端量规设计器 #27 的数据源）
    "/api/v1/ai-reviews/rubrics",
    "/api/v1/ai-reviews/rubrics/{rubric_id}",
    "/api/v1/ai-reviews/rubrics/{rubric_id}/versions",
    "/api/v1/ai-reviews/rubrics/{rubric_id}/versions/{version}",
    "/api/v1/ai-reviews/rubrics/{rubric_id}/versions/{version}/confirm",
    # #16：教师复核动线与发布批次（批阅工作台 #29 的后端）
    "/api/v1/reviews/queue",
    "/api/v1/reviews/reports/{report_id}",
    "/api/v1/reviews/reports/{report_id}/start",
    "/api/v1/reviews/reports/{report_id}/dimension-scores",
    "/api/v1/reviews/reports/{report_id}/comments",
    "/api/v1/reviews/reports/{report_id}/uncertainties/{uncertainty_id}/resolve",
    "/api/v1/reviews/reports/{report_id}/confirm",
    "/api/v1/reviews/batches",
    "/api/v1/reviews/batches/{batch_id}",
    "/api/v1/reviews/batches/{batch_id}/publish",
    "/api/v1/reviews/batches/{batch_id}/revoke",
    # #17：成绩读取、教学分析与异步导出（学生反馈页 #25 与教师图表 #30 的数据源）
    "/api/v1/grades/me",
    "/api/v1/grades/experiments/{experiment_id}/summary",
    "/api/v1/grades/experiments/{experiment_id}/distribution",
    "/api/v1/grades/experiments/{experiment_id}/common-issues",
    "/api/v1/grades/exports",
    "/api/v1/grades/exports/{export_id}",
    # #31：管理员跨账号审计视图（只读；写入仍由各业务模块完成）
    "/api/v1/operation-logs",
}


def test_openapi_exposes_only_base_contract_paths() -> None:
    assert set(create_app().openapi()["paths"]) == EXPECTED_PATHS


def test_committed_snapshot_matches_generated_spec() -> None:
    snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    assert snapshot["paths"] == create_app().openapi()["paths"]


def test_envelope_schema_is_part_of_the_contract() -> None:
    schemas = create_app().openapi()["components"]["schemas"]
    envelope = next(schema for name, schema in schemas.items() if name.startswith("ApiResponse"))
    assert {"code", "message", "data", "request_id"} <= set(envelope["properties"])


def test_prod_keeps_openapi_but_hides_docs() -> None:
    app = create_app(Settings(_env_file=None, app_env="prod", cors_origins="https://eelab.test"))
    assert app.docs_url is None
    assert app.redoc_url is None
    assert app.openapi_url == "/api/v1/openapi.json"
