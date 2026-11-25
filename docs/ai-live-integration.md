# 真实模型供应商端到端联调（#72）

评阅与证据链路（#11–#15）此前只对着假 provider 跑过：真实延迟、配额限速、成本与失败分级
都还是纸面结论。这条链路把 `deploy/.env` 换成真密钥后完整走一遍，并把数字记进
issue #72，本文件只留"怎么复现"。

## 前置

1. `cd deploy && cp .env.example .env`，填好 `MYSQL_ROOT_PASSWORD` / `S3_SECRET_ACCESS_KEY`
   等必填项，并配置至少一家真供应商：
   - `AI_DEFAULT_PROVIDER=openai`（或 `anthropic`），对应的 `AI_*_API_KEY` 填真密钥；
   - 想同时验证降级链，把另一家密钥也填上并设 `AI_FALLBACK_PROVIDERS`。
   - 单价先留 0 也可以，跑通后按账单回填 `AI_INPUT_COST_PER_MILLION_TOKENS` /
     `AI_OUTPUT_COST_PER_MILLION_TOKENS`，成本统计才有意义（该单价只用于统计，不是扣费凭证）。
2. 起栈并灌演示环境（账号、班级、实验任务、量规版本都来自 seed）：

   ```sh
   docker compose up -d --build
   sh scripts/seed.sh
   python scripts/smoke.py   # 先确认编排层健康，再谈模型联调
   ```

3. 准备 ≥5 份**真实学生报告**原件（docx/pdf），放进一个目录。issue 判据强调"真实"，
   用 seed 生成的演示报告不算满足。

## 执行

```sh
python3 deploy/scripts/live_ai_review.py --dir ./real-reports --count 5
```

脚本走与前端完全相同的 HTTP 链路（经 nginx，SSE 与签名地址路径和生产一致）：
教师登录 → 上传原件 → `/reports/import` → 等解析 → `POST /ai-reviews/jobs` →
进度轮询（`--sse` 改走事件流）→ 教师复核（采纳 AI 建议分；AI 因低置信未给分的维度
按 `--missing-score-ratio` 补）→ HIGH 不确定项裁决 → 确认 → 建批 → 发布。
结束时打印结论块与 `ai_model_call_logs` 的 SQL 汇总。

可选参数：`--email/--password`（默认 seed 的演示教师账号，仅存在于可丢弃的编排卷里）、
`--base-url`（默认从 `docker compose port` 推导）、`--skip-upload --report-ids`（复用已导入的报告）。

## 要记录进 issue #72 的数字

| 指标 | 口径 |
| --- | --- |
| 单份耗时分布 | 结论块 `job_seconds` ÷ 份数；`ai_model_call_logs` 的 avg/p95 `latency_ms` |
| token 与成本 | 按 operation 分组的 `in_tok/out_tok/cost_usd`，对照供应商账单回填单价 |
| 失败率与分类 | 按 status 分组的调用数；FAILED 行的错误码分布（瞬时 429/5xx/超时 vs 永久 4xx/坏响应） |
| `CELERY_REVIEW_RATE_LIMIT` | 出现 429 或排队拥塞时下调，空闲则按供应商 TPM/RPM 上限的 60–80% 设 |
| 需人工比例 | 结论块 `needs_human_dimensions`，即 `AI_SCORE_MIN_CONFIDENCE` 阈值下的实际占比 |

一次可复现的记录 = 供应商与模型名 + 完整命令行 + 上面的数字表 + 结论块原文，贴进 issue。

## 测试覆盖

- 假 provider 路径：`backend/tests/test_ai_gateway.py`、`test_evidence_analysis.py`、
  `test_task_understanding.py`（`provider_factory` 注入 Stub，全链路不触网）。
- 真 provider 代码路径（不发真实请求）：`backend/tests/test_ai_providers.py`（HTTP 形状与
  错误分级）、`backend/tests/test_ai_provider_live_paths.py`（`build_provider` 工厂、
  gateway↔真 provider 类的降级链、401 即刻换家、双家耗尽）。
- CI 不需要任何模型密钥；真实密钥只在本地 `deploy/.env` 里存在。

## 与既有文档的关系

实测结论回写 `docs/evidence-schema.md` 的出参示例与 `docs/api-contract-draft.md` 第 8 节。
真实产出与冻结结构冲突时走契约文档的变更规则，不就地改字段。
供应商适配层的键名契约见 `docs/ai-adapter-contract.md` 第 5 节，
由 `backend/tests/test_deploy_compose.py` 的键漂移守卫兜住。
