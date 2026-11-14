# AI 统一适配层调用契约（#12）

## 1. 边界

业务模块只能通过 `app.core.ai_gateway.ModelGateway.complete()` 调用模型，不能直接导入供应商客户端、读取 AI 密钥或拼接供应商请求。

```python
from app.api.deps import AiGateway
from app.core.ai import ChatMessage, ModelRequest


def extract(gateway: AiGateway) -> str:
    response = gateway.complete(
        ModelRequest(messages=[ChatMessage(role="user", content="待分析内容")]),
        operation="evidence.extract",
    )
    return response.content
```

在 FastAPI service 中使用 `AiGateway` 依赖时，调用日志会加入当前请求的数据库 Session；service 成功提交事务时，调用日志与业务变更一起提交。Celery 任务应显式创建 `session_scope()` 并将 Session 传给 `ModelGateway`。

## 2. 请求结构

- `ChatMessage.role`：`system`、`user` 或 `assistant`。
- `ChatMessage.content`：纯文本，或多模态内容块列表。
- 内容块使用供应商无关的字典结构，由 #14 约定具体 `type` 和字段。
- `model` 为空时使用 `AI_DEFAULT_MODEL`。
- `operation` 是稳定的业务操作名，如 `task.understand`、`evidence.extract`，用于审计和成本统计。

## 3. 供应商治理

调用顺序为 `AI_DEFAULT_PROVIDER` 加 `AI_FALLBACK_PROVIDERS`，重复供应商只调用一次。每个供应商最多执行 `AI_MAX_RETRIES + 1` 次；429、5xx、网络错误和超时按指数退避重试，客户端错误与无效响应不重试。

所有供应商失败时抛出 `ModelProviderError`，消息包含 `AI_PROVIDER_UNAVAILABLE`。业务 HTTP 层应映射为 `503 AI_PROVIDER_UNAVAILABLE`，不把供应商原始响应直接返回给客户端。

## 4. 审计与成本

`ai_model_call_logs` 每次尝试一行，记录：

- 供应商、模型、业务操作名、尝试序号和状态；
- 耗时、输入/输出 token、估算成本；
- 当前 `request_id`、供应商请求 ID 和请求哈希；
- 失败原因（截断到 2000 字符）。

默认不保存提示词、报告正文、图片内容或模型原始响应。成本由 `AI_INPUT_COST_PER_MILLION_TOKENS` 与 `AI_OUTPUT_COST_PER_MILLION_TOKENS` 估算，金额仅用于统计，不作为扣费凭证。

## 5. 配置

| 环境变量 | 作用 |
|---|---|
| `AI_DEFAULT_PROVIDER` | 默认供应商，当前支持 `openai`、`anthropic` |
| `AI_DEFAULT_MODEL` | 默认模型名 |
| `AI_FALLBACK_PROVIDERS` | 逗号分隔的降级供应商列表 |
| `AI_TIMEOUT_S` | 单次 HTTP 超时秒数 |
| `AI_MAX_RETRIES` | 单供应商最大重试次数 |
| `AI_RETRY_BACKOFF_S` | 指数退避初始秒数 |
| `AI_*_API_KEY` | 供应商密钥，使用 `SecretStr` |
| `AI_*_COST_PER_MILLION_TOKENS` | 输入/输出 token 成本估算 |
