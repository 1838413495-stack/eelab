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

## 复跑记录（2026-11-26，真实学生报告 + 真实中转）

同一密钥、同一 OpenAI 兼容中转（heyroute / deepseek-v4.1-flash）。本轮宿主机 docker CLI 缺失，
联调改用 `--base-url http://127.0.0.1:8081` 走 nginx HTTP、指标经脚本的 pymysql 直连回退取，
口径与容器内一致。

### 真实报告完整链路（本次主记录）

教师提供的真实学生实验报告 `3230433001 / 3230433005 / 3230433018 / 3230433026 / 3230433028.docx`
走 exp4 完整链路（上传→导入→解析→AI 评阅→教师复核→发布），全程 5/5 零失败：

| 实验 | 份数 | 作业 / 批次 | `job_seconds` | 需人工 | provider / 模型 | latency(ms) | in/out tok |
| --- | --- | --- | --- | --- | --- | --- | --- |
| exp4（RC 低通，本次补建的 ACTIVE 量规） | 5 | 作业 #11 / 导入批次 #7 / 发布批次 #10 | 48.2s | 4/15（26.7%） | openai / deepseek-v4.1-flash | 18910 / 20938 / 22723 / 26494 / 39687 | 33945 / 14348 |

同一密钥、同一中转的对照记录（同日早些时候，exp2 现成 ACTIVE 量规、仅剩 3 个干净学号）：
3/3 成功、`job_seconds` 36.2s、需人工 5/9（55.6%）、latency 12.2/27.3/31.1s，可与上表交叉验证。

单调用 max 39.7s 仍落在 `AI_TIMEOUT_S=60` 之内，本轮**未**复现超时或 `AI_STRUCTURED_OUTPUT_INVALID`；
SSE 与轮询两条进度链路正常（QUEUED→MODEL_CALL→SCORING→COMPLETED）。

### 产品修复后的复跑验证（同日，重启 worker 加载新代码）

三项产品修复（超时默认、结构化输出可重试、rebind）落代码后，重启 celery worker（无 `--reload`，
源码卷挂载但需重启才生效），用同一批真实报告再走一遍完整链路验证不回归：

| 实验 | 份数 | 作业 / 批次 | `job_seconds` | 需人工 | latency(ms) | in/out tok |
| --- | --- | --- | --- | --- | --- | --- |
| exp4 | 5（报告 83–87，学号 20260011–15） | 作业 #14 / 导入批次 #11 / 发布批次 #13 | 69.0s | 6/15（40.0%） | 10667 / 16395 / 20571 / 40978 / 59651 | 33945 / 12035 |

5/5 零失败、`ai_model_call_logs` 全 `SUCCESS`。**单调用 max 59.65s 已贴着旧 `AI_TIMEOUT_S=60`
上限**——这正是把默认上调到 120 的实测依据：尾延迟再抖一点就会触发超时重试风暴。
rebind 修复单独验证：对已 `PUBLISHED` 的报告 83 调 `POST /reviews/reports/83/start` 返回
**200**（修复前 409 `REVIEW_REPORT_NOT_REVIEWABLE`），报告重置回 `AWAITING_REVIEW` 并绑最新 AI 结果。

### exp4 从零到 ACTIVE 量规（真实产品路径）

seed 只为 exp1–3 造了量规，exp4 是空量规、发 AI 作业秒败 `AI_RUBRIC_VERSION_MISSING`。补齐走的是
教师端 #27 评分量规页的新建→编辑 3 维（data/analysis/circuit，权重 30/40/30 与 exp1–3 一致）
→确认版本：`POST /ai-reviews/rubrics` + `POST /ai-reviews/rubrics/{id}/versions/1/confirm`。
确认返回 `ACTIVE`、`rubric_id=4`、`confirmed_by=2`（陈老师）后作业 #11 才拿到 5/5。这条路径本身
可复现，但 **issue 判据要求"新实验必须先建量规才能评阅"是真实缺口**——UI 未提示、错误码不显眼。

### 脚本在 --skip-upload 下暴露的两个缺口（本次已修）

1. **CONFIRMED 报告重跑浪费一次模型调用**：`--skip-upload --report-ids ...` 会先无条件发
   `POST /ai-reviews/jobs` 重跑 AI，再撞 `/reviews/reports/{id}/start` 409 `REVIEW_REPORT_NOT_REVIEWABLE`
   （报告已 CONFIRMED）。**修复**：脚本按首份报告状态跳过 AI 作业与教师复核——`CONFIRMED`
   直接走「仅建发布批次」分支，`PUBLISHED` 连批次也跳过（复用模式完成）。
2. **`--skip-upload` 的批次 experiment_id 错位**：脚本 `POST /reviews/batches` 从 `pick_experiment`
   自动选（默认 exp1）取 experiment_id，而不是报告实际所属实验。**修复**：`--skip-upload` 未显式
   传 `--experiment-id` 时，用 `report_ids[0]` 反查 `GET /reports/{id}` 的 `experiment_id` 并保持一致。

### 迭代联调中观察到的链路问题（网关/编排层，与报告内容无关）

以下几项为早前反复触发时记录的链路行为，**本轮已在产品代码中修复**（见下「产品侧修复」）：

1. **超时重试风暴**：默认 `AI_TIMEOUT_S=60` 对慢中转的尾延迟过紧，偶发 `read timeout` 触发
   `AI_MAX_RETRIES` 重试，单维度最长可达 3×60s。
2. **结构化输出失败不重试且不可观测**：`AI_STRUCTURED_OUTPUT_INVALID` 归 `retryable=False`，
   且该调用在 `ai_model_call_logs` 里仍记 `SUCCESS`（HTTP 成功、token 已计），失败只落在
   `ai_review_job_items.error_code`——SQL 汇总会**低估失败率**。
3. **已发布报告不能就地复评**：复用 PUBLISHED 报告发新 job 后，复核 `/start` 直接 409
   `REVIEW_REPORT_NOT_REVIEWABLE`，与既有 `REVIEW_AI_RESULT_STALE` 缺口同源（缺 rebind/重开路径）。

### 产品侧修复（本次已改，按 ONE-PR 规则各起一个 PR）

1. **超时默认上调**（`backend/app/core/config.py`、`deploy/.env.example`）：`AI_TIMEOUT_S`
   默认 `60→120`，给慢中转尾延迟留出余量；部署侧仍可用环境变量覆写。
2. **结构化输出失败可重试且计入失败率**（`backend/app/core/ai_gateway.py`、
   `backend/app/modules/ai_review/scoring_steps.py`）：`ModelGateway.complete()` 新增可选
   `validator` 回调，HTTP 成功后先校验输出结构；校验失败按 `AI_STRUCTURED_OUTPUT_INVALID`
   记 `RETRY`/`FAILED`（不再误记 `SUCCESS`），可重试则退避重试、耗尽后以
   `retryable=False` 抛出。`MODEL_CALL` 把 `scoring.parse_scoring_output` 作为 validator 传入，
   坏响应在模型调用层重试（重发请求才可能产出不同输出）。`SCORING` 阶段对**已缓存**的模型输出做
   语义聚合（越界维度等），是确定性检查，失败仍按 `StepPermanentError` 落终局——重试同一份缓存
   没有意义，重试的价值全在 MODEL_CALL 的重新调用。
3. **已发布报告可就地复评（rebind）**（`backend/app/modules/review/service.py`）：
   `start_review` 放开状态守卫，允许 `CONFIRMED`/`PUBLISHED` 报告重开复核，重置回
   `AWAITING_REVIEW` 并记录更新人/时间，使复用报告发新 job 后能继续走教师复核。

### 脚本侧修复（本次已改，`deploy/scripts/live_ai_review.py`）

- `pick_experiment` 改为按 `/auth/me` 班级交集过滤可导入实验、PUBLISHED 优先，避免选中无班级
  或非本教师班级的实验导致 `POST /reports/import` 403。
- `compose()` 捕获 `FileNotFoundError`；`audit_summary` 在 docker 不可用时经 pymysql 直连
  `MYSQL_PORT` 出指标，使脚本不依赖 docker CLI。
- `audit_summary` 指标按本轮 `created_at >= 起点` 过滤，避免把历史（含旧密钥期）调用混入本轮。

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
