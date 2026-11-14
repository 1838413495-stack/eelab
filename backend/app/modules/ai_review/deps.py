"""ai_review 模块依赖装配点。

路由通过 ``get_ai_review_service`` 注入 service；跨模块调用只走对方 service 公共接口。
"""

from __future__ import annotations

from app.api.deps import AiGateway, DbSession
from app.modules.ai_review.evidence_service import EvidenceAnalysisService
from app.modules.ai_review.rubric_service import RubricService
from app.modules.ai_review.service import AiReviewService


def get_ai_review_service(db: DbSession) -> AiReviewService:
    return AiReviewService(db)


def get_rubric_service(db: DbSession) -> RubricService:
    return RubricService(db)


def get_evidence_analysis_service(db: DbSession, gateway: AiGateway) -> EvidenceAnalysisService:
    return EvidenceAnalysisService(db, gateway=gateway)
