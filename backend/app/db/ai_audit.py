"""模型供应商调用流水，保存可审计的调用元数据而不保存提示词正文。"""

from __future__ import annotations

from decimal import Decimal
from enum import StrEnum

from sqlalchemy import BigInteger, Enum, Index, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, IdMixin


class ModelCallStatus(StrEnum):
    RETRY = "RETRY"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"


class AiModelCallLog(IdMixin, CreatedAtMixin, Base):
    __tablename__ = "ai_model_call_logs"
    __table_args__ = (
        Index("ix_ai_model_call_logs_provider_created", "provider", "created_at"),
        Index("ix_ai_model_call_logs_status_created", "status", "created_at"),
    )

    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    operation: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[ModelCallStatus] = mapped_column(Enum(ModelCallStatus), nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    estimated_cost: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, default=Decimal("0")
    )
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    request_id: Mapped[str | None] = mapped_column(String(64))
    provider_request_id: Mapped[str | None] = mapped_column(String(128))
    response_chars: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(Text)
    actor_user_id: Mapped[int | None] = mapped_column(BigInteger)
