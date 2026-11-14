"""跨模块通用依赖。"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.core.ai_gateway import ModelGateway
from app.db.session import get_db

DbSession = Annotated[Session, Depends(get_db)]


def get_ai_gateway(request: Request, db: DbSession) -> ModelGateway:
    return ModelGateway(request.app.state.settings, audit_session=db)


AiGateway = Annotated[ModelGateway, Depends(get_ai_gateway)]
