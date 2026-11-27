"""配置与密钥管理。

约定：
- 配置只从环境变量与 `.env` 读取，禁止在代码中写死环境差异。
- 密钥类字段一律使用 ``SecretStr``，禁止整体打印 Settings。
- 新模块按前缀扩展命名空间（#8 ``S3_``、#12 ``AI_``），不在业务代码里读裸环境变量。
"""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

AppEnv = Literal["dev", "test", "prod"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        case_sensitive=False,
    )

    app_env: AppEnv = "dev"
    app_name: str = "eelab-backend"
    app_version: str = "0.1.0"
    git_sha: str = "unknown"

    api_v1_prefix: str = "/api/v1"
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:5173"]

    log_level: str = "INFO"
    log_json: bool = False

    database_url: str = "mysql+pymysql://eelab:eelab@127.0.0.1:3306/eelab?charset=utf8mb4"
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_pool_recycle_s: int = 1800
    db_echo: bool = False

    redis_url: str = "redis://127.0.0.1:6379/0"
    celery_broker_url: str = "redis://127.0.0.1:6379/1"
    celery_result_backend: str = "redis://127.0.0.1:6379/2"

    # #6：会话有效期（秒）。默认 12 小时，覆盖一次实验课加上课后补交报告的时段。
    auth_session_ttl_s: int = 43200

    # #10：队列与进度反馈。重试次数与退避是行级重试的上限，限流按队列分别设——
    # 解析受对象存储带宽限制，评阅受模型供应商配额限制，两者不该共用一个数值。
    celery_max_retries: int = 3
    celery_retry_backoff_s: int = 30
    celery_retry_max_backoff_s: int = 600
    celery_review_rate_limit: str = "30/m"
    # 单份报告的最长合理耗时。超过它就认定这一行卡死了（Worker 被杀、进程挂住），
    # 恢复入口才敢把它重排。#12 的模型调用若整体变慢，调大这个值而不是调小重试次数。
    celery_item_stale_after_s: int = 900

    # #10：SSE 轮询间隔、心跳与单条流的最长存活时间。心跳 15 秒是接口规范第 9 节
    # 定死的，中间件与网关的空闲超时都按它留量。
    sse_poll_interval_ms: int = 1000
    sse_heartbeat_s: int = 15
    sse_max_runtime_s: int = 1800

    # #8：对象存储（SeaweedFS 的 S3 网关，path-style）。凭据只在服务端参与签名，
    # 浏览器与 Worker 拿到的都是限时预签名 URL，因此桶不需要匿名可读。
    s3_endpoint: str = "http://127.0.0.1:8333"
    # 预签名 URL 面向的是浏览器，签名里的 host 必须与浏览器实际访问的一致，
    # 所以面向外部的地址与容器内部地址分开；留空表示两者同一处。
    s3_public_endpoint: str = ""
    s3_region: str = "us-east-1"
    s3_bucket: str = "eelab-uploads"
    s3_access_key_id: str = ""
    s3_secret_access_key: SecretStr | None = None
    s3_request_timeout_s: int = 15
    # 直传的窗口要覆盖"选完文件到浏览器真正 PUT 完"，下载只要够打开一次。
    s3_presign_upload_ttl_s: int = 900
    s3_presign_download_ttl_s: int = 300
    # 代理上传走 API 进程，字节要进内存，因此上限远低于直传；直传不过后端，只受类别上限约束。
    s3_proxy_max_bytes: int = 5 * 1024 * 1024
    s3_max_upload_bytes: int = 200 * 1024 * 1024

    # #9：报告编写与提交的窗口参数。自动保存走"最小间隔 + 合并窗口"两个数：前者挡住
    # 编辑器抖动打爆数据库，后者决定草稿版本多久才切一次新的，两者都可以独立调。
    report_draft_min_interval_s: int = 2
    report_draft_snapshot_interval_s: int = 300
    # 正文按序列化后的字节数计；编辑器的富文本块本身远小于此，超了就是贴进了大段 base64。
    report_content_max_bytes: int = 1 * 1024 * 1024
    # "重复提交"的两条判据：间隔过短，或正文高度相似（0–1，字符二元组 Dice 系数）。
    report_duplicate_window_s: int = 120
    report_duplicate_similarity: float = 0.90
    # 单次批量导入的条数上限；历史报告导入是教师手动挑选文件，不追求大批量吞吐。
    report_import_max_items: int = 100

    # #11：文档解析与 OCR 引擎策略。auto 模式下优先探测本地 Docling / PyMuPDF / PaddleOCR，
    # 缺省或未配置 sidecar 时平滑退回到内置标准库解析与图片头读取。
    parsing_doc_backend: Literal["auto", "docling", "pymupdf", "builtin"] = "auto"
    parsing_ocr_backend: Literal["auto", "paddleocr", "http", "none"] = "auto"
    parsing_ocr_endpoint: str = ""
    parsing_timeout_s: float = 30.0

    ai_default_provider: str = "openai"
    ai_default_model: str = "gpt-4o-mini"
    ai_fallback_providers: Annotated[list[str], NoDecode] = []
    ai_timeout_s: float = 120.0
    ai_max_retries: int = 2
    ai_retry_backoff_s: float = 1.0
    ai_openai_base_url: str = "https://api.openai.com/v1"
    ai_openai_api_key: SecretStr | None = None
    ai_anthropic_base_url: str = "https://api.anthropic.com/v1"
    ai_anthropic_api_key: SecretStr | None = None
    ai_input_cost_per_million_tokens: float = 0.0
    ai_output_cost_per_million_tokens: float = 0.0

    # #15：维度建议分的置信度下限（docs/evidence-schema.md 第 4 节）。
    # 低于它 AI 不许直接给分——降为 NEEDS_HUMAN_REVIEW 并补 LOW_CONFIDENCE 不确定项。
    ai_score_min_confidence: float = 0.6

    @field_validator("cors_origins", "ai_fallback_providers", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @model_validator(mode="after")
    def _check_prod_hardening(self) -> Settings:
        if self.app_env == "prod" and "*" in self.cors_origins:
            raise ValueError("生产环境禁止使用通配 CORS 来源")
        return self

    @property
    def is_prod(self) -> bool:
        return self.app_env == "prod"

    @property
    def s3_browser_endpoint(self) -> str:
        """预签名 URL 对外用哪个地址。

        签名里的 host 必须与浏览器实际访问的一致，所以容器内部地址不能直接给浏览器；
        留空 ``S3_PUBLIC_ENDPOINT`` 表示两者同一处（本机直连宿主 8333 就是这种情形）。
        """
        return self.s3_public_endpoint or self.s3_endpoint

    @property
    def docs_enabled(self) -> bool:
        return not self.is_prod


@lru_cache
def get_settings() -> Settings:
    return Settings()
