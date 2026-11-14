# 数据模型（issue #5）

本文是 #5 的交付说明与下游任务的读表入口。表结构的唯一事实来源是
`backend/app/modules/*/models.py` 与 `backend/app/db/`（`base.py` 命名规范、`types.py` 时间类型、`audit.py` 操作记录），
迁移是线性链：基线 `429fe21c8dba_core_tables.py` → `ff262f8ea87f_auth_sessions.py`（#6）→
`235951d8cbb9_files.py`（#8）→ head `b7e91f4d2a6c_report_submission.py`（#9）。
本文只写"为什么这样建"和"下游怎么用"，不复制列清单。

范围：用户 / 课程 / 教学班 / 实验任务 / 报告模板 / 评分量规 / 学生报告 / 评阅任务 / 证据记录 / 教师确认 / 成绩发布 /
文件对象，外加历史版本表与操作记录表。#6 追加认证会话表 `auth_sessions`，#8 追加文件元数据表 `files`
并给三处 `file_id` 补上外键，#9 追加异常标记 `report_anomalies` 与导入批次/条目
`report_import_batches`/`report_import_items` 并给 `report_versions` 补 `file_id`；仍不含队列执行记录（#10）、
模型调用与成本流水（#12）。

## 1. 全局规则

| 规则 | 落地方式 |
|---|---|
| 主键 | 全部表 `id: BigInteger` 自增；JSON 里是 number，客户端不得假设连续或有序 |
| 列名 | `snake_case`，与 Pydantic/JSON 字段同名，不做 camelCase 转换（接口规范第 5 节） |
| 时间 | `UTCDateTime` = MySQL `DATETIME(3)`，库中存无时区的 UTC 值，读写经类型装饰器转换 |
| 时间默认值 | Python 侧 `utc_now()`，不用 `CURRENT_TIMESTAMP`——开发机 `time_zone=SYSTEM` 常是本地时区，服务端默认值会直接写进北京时间字符串 |
| 枚举 | 原生 `ENUM`，取值大写蛇形，与接口契约字符串一致 |
| 分数与金额 | `NUMERIC(6,2)`；权重百分比 `NUMERIC(5,2)` 并有 `0..100` 的 CHECK；置信度 `NUMERIC(5,4)` 表示 `0..1` |
| 标识符长度 | 由 `NAMING_CONVENTION` 生成，MySQL 上限 64 字符，`tests/test_data_models.py` 逐个校验 |
| 外键 | 每个外键都显式写 `ondelete` 与 `onupdate`，禁止依赖隐式 `NO ACTION` |
| 表内列顺序 | Mixin 列（`id`/`created_at`/`updated_at`）在 DDL 里落在最后，这是声明顺序的必然结果，不要为了"好看"手改迁移 |

约束命名规范（`app/db/base.py` 的 `NAMING_CONVENTION`）：

```python
{
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}
```

`ck` 模板要求 CHECK 显式给一个短名（如 `semester_range`），否则 Alembic 直接抛 `InvalidRequestError`；
复合唯一键与复合索引必须写全名，否则 `uq_/ix_<table>_<column_0>` 会在同表多列组合时撞名。

## 2. 表清单（37 张：#5 基线 32 + #6 会话表 + #8 文件表 + #9 异常与导入三张）

| 归属 | 表 | 建这张表的原因 |
|---|---|---|
| users | `users` | 三种角色共用一张主档：`student_no`/`email` 唯一，`role` 与 `status` 建复合索引供名单与登录筛选 |
| users | `user_role_changes` | 角色变更必须可审计；`from_role`/`to_role`/`operator_id`/`reason` 一次一行，不改历史。`from_role` 可空即"首次授权"，避免建号时伪造前值 |
| auth | `auth_sessions` | #6 的不透明会话表：`token_hash` 只存 `sha256` 摘要（原文令牌不落库、不可逆），`expires_at`/`revoked_at` 支撑过期与登出。角色与可见范围**不写进令牌也不写进这张表**，每次请求现算，所以改角色、停账号在下一个请求即刻生效，账号被删时行随 `users` 级联消失 |
| teaching | `courses` | `code` 唯一；`academic_year` 用字符串（`2026-2027`）而非整数，避免把学年误当数量 |
| teaching | `teaching_classes` | `(course_id, name)` 唯一，是 #6 数据可见范围的归属单元 |
| teaching | `class_students` | 名单是"一行一名成员 + 状态"，移出置 `REMOVED` 并记 `removed_at`；重复全量设置走 upsert，不堆积历史行 |
| teaching | `class_teachers` | 教师与班的教学关系（`LEAD`/`CO_TEACHER`），#6 的教师可见范围直接查它 |
| experiments | `experiments` | `(course_id, title)` 唯一；`due_at + status` 复合索引服务"待截止"轮询 |
| experiments | `experiment_class_targets` | 发布到哪些班；`(experiment_id, class_id)` 唯一，撤回不删行 |
| experiments | `experiment_materials` | `file_id` 已由 #8 补上外键（`235951d8cbb9`）；一份材料指向一个对象，字节不进这张表 |
| experiments | `report_templates` | 模板按 `version` 成行，`(experiment_id, version)` 唯一；历史报告永远指向它当时用的模板；`task_understanding_job_id` 关联 #13 任务理解作业 |
| experiments | `report_template_sections` | `(template_id, key)` 唯一；`key` 是前端字段名与证据定位的锚点，改名即破坏历史数据 |
| experiments | `task_understanding_jobs` | #13 任务理解与模板草案生成作业；`idempotency_key` 唯一防重复执行 |
| experiments | `experiment_task_drafts` | #13 任务理解草案版本行（`(experiment_id, version)` 唯一），确认前为 `DRAFT`、确认后为 `CONFIRMED` |
| experiments | `experiment_task_draft_fields` | 六大核心任务字段（目的/原理/操作/参数/数据记录/报告规范）及 `PRESENT`/`MISSING`/`UNCERTAIN` 状态 |
| experiments | `experiment_task_field_evidences` | 任务草案字段来源证据定位（`block_id`/`page`/`section_path`/偏移/`bbox`） |
| reports | `reports` | `(experiment_id, student_id)` 唯一：一个学生一份报告，重交只加版本；`latest_version`/`submitted_version` 分开存，退回与撤回才能各自判断。`status` 八值由 #9 定稿（`b7e91f4d2a6c`，去掉基线预留的 `AI_REVIEWED`/`TEACHER_REVIEWED`，见规范第 13 节）；`parse_attempts` 是解析重试预算——放行上而不塞进 Celery 消息，Worker 重启后它还在库里 |
| reports | `report_versions` | 历史版本表：`content` 是 JSON，`kind` 区分草稿/提交/导入/回滚，`content_hash` 供去重与差异比较。`updated_at` 是草稿合并窗口的锚点（窗口内的自动保存原地更新这一行，见第 13.3 节）；`file_id` 只在 `source=IMPORTED` 的版本上有值，指向 #8 的原件——#11 回填 `content` 之前那是该版本唯一的实体 |
| reports | `report_submissions` | 提交幂等记录：`idempotency_key` 唯一，重复提交返回首个结果而不是第二个版本行 |
| reports | `report_anomalies` | 异常是叠在 `status` 之上的标记，不是第九个状态：一次提交既要"在流程里"又要"有问题"，把问题做成状态就得让 `TRANSITIONS` 乘一倍，而且两件独立的事被迫排出一条线。`kind` 只有会落库的两类（`DUPLICATE_SUBMISSION`/`PARSE_FAILED`），`error_code` 存码不存解析器原文（异常行要能被前端按码分支），`resolved_by`/`resolved_at` 让"谁处理的"成为追溯的一部分。#9 只建这两类：`IMPORTED` 的解析在 #11，没接上时以 `PARSE_FAILED` + `REPORT_PARSE_UNWIRED` 落进待办，接上后点一次"重新解析"即补算 |
| reports | `report_import_batches` | 一次导入一行，`total`/`created`/`failed` 就是回执的账；`idempotency_key` 全局唯一，口径与 `ai_review_jobs` 一致（键代表这次动作，不代表这批文件）。整批被拒的请求不建这张表——否则重传会先命中那条记错 `file_id` 的历史批次 |
| reports | `report_import_items` | 逐条结果落库而不是只回给调用方：`200 + data.failed_items` 里的每一条都要能在事后回放时重新读出，`outcome` + `error_code` + `reason` 是"这批为什么少了 3 份"的唯一依据。`student_id`/`report_id` 可空正是失败行的形状（学号查不到人时两边都没有），`file_id` 外键 `RESTRICT`：被导入引用过的原件不能被删掉，删了这条历史就无从复核 |
| ai_review | `rubrics` / `rubric_versions` | 量规与版本分离，版本按 `(rubric_id, version)` 唯一；`config` 是授权的 JSON（动态量规） |
| ai_review | `rubric_dimensions` / `rubric_check_items` | 维度与检查点规范化存储，权重与满分是列而不是 JSON，成绩口径要能直接聚合 |
| ai_review | `ai_review_jobs` | 作业级状态与进度：`status`/`stage`/`progress` 三列对应接口规范第 9 节的 SSE 事件；`idempotency_key` 唯一防重复入队 |
| ai_review | `ai_review_job_items` | 单份报告的任务项，`(job_id, report_id)` 唯一，重试与部分失败靠它表达 |
| ai_review | `ai_results` | 一次评阅结果快照，`status` 含 `SUPERSEDED`，AI 重评不覆盖历史结论 |
| ai_review | `ai_result_scores` | 维度分：`score`/`confidence`/`verdict`/`rationale`，`verdict` 决定是否必须人工确认 |
| ai_review | `ai_evidences` | 证据记录，字段见第 4 节，是 UI 线（#29）标注表达的依据 |
| ai_review | `ai_uncertainties` | 不确定项：`code`/`reason`/`severity`/`status` + 处置人与时间，#15 的复核队列读它 |
| review | `teacher_reviews` | 教师确认单：`mode` 区分全量/聚焦，`total_score` 是最终分，`CONFIRMED` 后才允许发布 |
| review | `teacher_dimension_scores` | `(review_id, dimension_id)` 唯一；同时存 `ai_score` 与 `score` 并带 `is_overridden`，改分依据要能对比 |
| review | `teacher_review_comments` | 批注可挂在维度、`section_key` 或整篇上，`visibility` 决定学生是否可见 |
| review | `score_changes` | 改分流水：`before_score`/`after_score`/`reason`/`actor_id`，一次改一行，不覆盖 |
| grades | `grade_publications` | 一次发布一个批次，`status` 为 `DRAFT`/`PUBLISHED`/`REVOKED`（#16 两步走）；`published_at` 可空，幂等键唯一 |
| grades | `grade_publication_items` | 发布快照里冗余 `total_score` 与 `rubric_version_id`：成绩以发布时点为准，后续改分不能追溯改动已发布成绩。#17 补 `review_id` 指向产生快照的那次确认复核，维度分与批语都从这一行取 |
| grades | `grade_exports` | 导出任务与文件（`file_id` 外键由 #8 补）、幂等键、错误码；导出是异步的，状态列与 `ai_review_jobs` 保持同一形状。#17 补 `include_comments`（请求口径）与 `attempts`（领取预算，条件更新用） |
| files | `files` | #8 的对象元数据：字节在网关里，库里只放"谁传的、给谁看、多大、什么类型、对象键是什么"。`storage_key` 唯一而不是 `name`——键是按 UUID 生成的随机路径，与原始文件名彻底解耦，因为签名地址会把键暴露在浏览器地址栏里，重名不冲突、同名不同人也不泄露身份；`name` 只用于展示与下载头。`owner_user_id` 与 `class_id` 是两条可见范围来源（后者可空：PRIVATE 文件没有班级，不该为了填列假装属于某个班），外键全 `RESTRICT`，被引用的文件不许被连带删掉 |
| db | `operation_logs` | 统一操作记录表：谁、以什么角色、对什么对象、哪个 `request_id`、载荷 `detail` |

## 3. 关系主干

```text
users ──┬── teaching_classes ── courses ──┐（class_students / class_teachers 挂在 teaching_classes 上）
        │                                 │
        │        experiments ─────────────┘
        │          ├── experiment_class_targets → teaching_classes
        │          ├── experiment_materials
        │          └── report_templates → report_template_sections
        │
        ├── reports ──┬── report_versions（内容 JSON；导入版另指 files）
        │     │       ├── report_submissions（幂等键）
        │     │       └── report_anomalies（异常标记，OPEN/RESOLVED）
        │     ├→ experiments / report_templates / users
        │     └→ report_import_batches（导入产生的报告指回它的批次）
        │
        ├── report_import_batches ── report_import_items ──→ files / users / reports
        │     └→ experiments / users
        │
        ├── rubrics ── rubric_versions ── rubric_dimensions ── rubric_check_items
        │       （rubrics.experiment_id 与 course_id 二选一可空：量规按实验或按课程复用）
        │
        ├── ai_review_jobs ── ai_review_job_items ── ai_results
        │     │                                       ├── ai_result_scores → rubric_dimensions
        │     │                                       ├── ai_evidences / ai_uncertainties
        │     └→ experiments / rubric_versions / users
        │            └── report_templates.generated_by_job_id（AI 草稿模板的来源作业，见下文）
        │
        └── teacher_reviews ──┬── teacher_dimension_scores → rubric_dimensions
                              ├── teacher_review_comments（dimension_id / section_key 可空）
                              └── score_changes
                                    └→ grade_publications → grade_publication_items → grade_exports
```

主干只有一条：**报告是中心**。`reports` 指向"哪个实验、哪个模板版本、哪个学生"，AI 结果与教师确认都挂在报告上，
成绩发布再从确认结果里取快照。任何新状态都应该问"它是报告的一条状态，还是某次作业的状态"，不要往第三处放。

#9 的三张表都在往这条主干上挂，没有开第二处中心：`report_anomalies` 是报告的标记（`report_id` 级联删除，
报告没了异常也没意义），导入的两张表则是"一批报告是怎么来的"——所以 `reports.import_batch_id` 用
`SET NULL`（批次是来源记录，删它不该顺手删掉学生的报告），而 `report_import_items.report_id` 同样
`SET NULL`、`batch_id` 用 `CASCADE`（条目属于批次，但它指向的那份报告是独立事实）。

`files` 故意不在主干上。它是被三处引用的叶子（`experiment_materials`、`ai_evidences`、`grade_exports` 的
`file_id`），本身不认识报告也不认识实验——分类靠 `category` 列，业务归属留在引用它的那张表里。
这样"一份文件被几个地方引用"是查询出来的事实，而不是文件行自己的声明，#11 的保留期判断和删除保护都靠这个方向反查。

模块边界仍然成立：跨模块外键用字符串表名声明，不建 `relationship()`，因此 `modules/<a>` 不会 import `modules/<b>` 的 models。
代价是跨模块关联要靠 service 层显式查询，好处是 #6/#7 的查询范围可以按鉴权结果裁剪，不被隐式懒加载绕过。

唯一一处需要评审的反向依赖：`report_templates.generated_by_job_id → ai_review_jobs.id`（`SET NULL`）。
它表达"这个模板是哪次 AI 草稿作业生成的"，是 #12 的可追溯要求；若后续认为方向不合适，改为在 `ai_review_jobs` 上记
`generated_template_id` 即可，两边都已是 `ON DELETE SET NULL` 语义，迁移成本低。

## 4. 证据表与 UI 标注表达（供 #29 确认）

`ai_evidences` 一行是一条可点击的证据，不是一段文本：

| 列 | 语义 |
|---|---|
| `result_id` / `dimension_id` | 证据属于哪次结果、哪个维度；维度可空表示整篇级证据 |
| `source` | `REPORT`（报告正文）或 `MATERIAL`（实验指导书等附件），决定前端从哪一侧渲染 |
| `kind` | `TEXT` / `FORMULA` / `TABLE` / `CODE` / `IMAGE`，决定标注框的样式与查看器 |
| `report_version` | 钉住证据产生时的报告版本号；AI 重评后旧证据仍指向旧版本，不会指错位置 |
| `section_key` | 指向 `report_template_sections.key`，段落级锚点，前端据此滚动定位 |
| `page` / `start_offset` / `end_offset` | 纯文本用 offset 区间（半开区间，字符索引）；图片/文档用页码加区域 |
| `locator` | JSON，装 `kind` 无法用固定列表达的坐标：图片框 `{x,y,w,h}`、表格 `{row,column}`、代码 `{line_from,line_to}` |
| `excerpt` | 服务端截好的引用片段，前端直接显示；即使原稿被改也保留当时的文本 |
| `file_id` | `source=MATERIAL` 时指向具体附件对象，#8 建表后外键已补（`235951d8cbb9`）；字节、可见范围与保留期都在 `files` 那边，这一列只负责"点进去能看到哪份材料" |
| `confidence` | 该条证据自身的置信度，与维度分置信度分开，UI 可只对低置信证据打问号 |

约定：`start_offset`/`end_offset` 只在 `source=REPORT` 且 `kind` 为文本族时有意义；
`locator` 的键由 `kind` 决定，新增形态必须同时给 #29 一份示例，不能只改后端。

`locator` 键表、偏移计算口径与 `ai_uncertainties.code` 的取值已冻结在 [evidence-schema.md](evidence-schema.md)；
图片框 `bbox` 用 0–1 归一化坐标，不用像素。

## 5. JSON 字段白名单

issue #5 的约束是"JSON 字段仅用于报告内容与动态量规；关键关系、状态与评分结果规范化存储"。全库 4 处 JSON：

| 位置 | 用途 | 说明 |
|---|---|---|
| `report_versions.content` | 报告内容 | 模板驱动的结构，段落数量与类型随模板变化，规范化会退化成按模板建表 |
| `rubric_versions.config` | 动态量规 | 维度组合、判分策略等随版本演进的定义；权重与满分仍然另有列，聚合成绩不读 JSON |
| `operation_logs.detail` | 审计载荷 | 前次/后值、受影响 id 列表这类不参与查询的快照；查询条件一律走独立列 |
| `ai_evidences.locator` | 标注坐标 | 见第 4 节；能落到 `kind`/`page`/`offset` 的都先用列表达 |

后两处是白名单的已评审扩展，不是新的授权方向。判断标准不变：**会进 WHERE、会参与评分或权限判断的值必须是列**；
只有结构本身随模板/量规/事件类型变化的载荷才允许进 JSON。新增 JSON 列需要同步更新本表与 `tests/test_data_models.py::test_json_columns_stay_inside_the_whitelist`。

## 6. 迁移：生成、重放与已知坑

常用命令（`backend/` 目录内）：

```bash
uv run alembic upgrade head          # 应用到最新
uv run alembic downgrade base        # 回滚到空库
uv run alembic check                 # models.py 与库结构是否漂移
uv run alembic revision --autogenerate -m "..."
uv run alembic upgrade base:head --sql   # 给 DBA 出评审脚本
```

基线、#6 的会话表、#8 的文件表与 #9 的异常/导入表都已在 MySQL 8.4 上验证过完整闭环：`upgrade head` → `check` 无漂移 →
`downgrade base` 清空 → 再次 `upgrade head` 成功，双向 `--sql` 渲染均通过。校验由 `tests/test_migrations.py` 承担，只在设置
`MIGRATION_TEST_URL`（指向一个可丢弃的空 schema）时运行，本地默认跳过，CI 用 MySQL service 容器提供。

迁移是**线性链**，`down_revision` 取生成时的 `uv run alembic heads` 输出（现在是 `b7e91f4d2a6c`）：四条并行轨道按
#6 → #10 → #8 → #9 的顺序合并，每个轨道只在链尾追加一个修订，alembic 不出现分叉。实际上 #10 一行迁移都没加
（批次聚合复用 `ai_review_jobs`、行状态复用 `ai_review_job_items`），所以链上是"基线 → #6 → #8 → #9"四环。新增修订要同步
`test_migrations.py` 的 `REVISION_CHAIN` 与三张计数表。

三条必须知道的 MySQL 事实：

1. **降级里的 `op.drop_index` 只能出现在"这个索引不再被外键使用"之后。** 索引仍被外键使用时 `DROP INDEX` 报 1553，
   `SET FOREIGN_KEY_CHECKS=0` 也挡不住，半路失败会留下一个既不是 head 也不是 base 的库。经验法则分两种：
   **随表一起消失的索引不用写**（`DROP TABLE` 连带删掉它，比如 `files` 自己的两个复合索引，其中
   `ix_files_owner_created` 还背着 `owner_user_id` 的外键，想单独删也删不掉）；**补在既有表上的索引必须显式删**，
   且排在同一次 `downgrade()` 的 `drop_constraint(type_="foreignkey")` 之后——#8 给 `grade_exports.file_id` 和
   `ai_evidences.file_id` 建的索引、#9 给 `report_versions.file_id` 与 `reports.import_batch_id` 建的索引都是这个情形，
   `test_migrations.py` 里"降级 SQL 恰好四条 `DROP INDEX`、且没有一条落在 `files` 上"拦的是这个顺序。基线迁移的
   `downgrade()` 之所以把 autogenerate 生成的 60 条 `drop_index` 手工删干净，是因为它一次要撤 32 张表，
   全部索引都能随 `DROP TABLE` 走，注释写在函数开头。
2. **改 `ENUM` 取值表是原地按位替换，不是重新解释。** #9 撤掉 `AI_REVIEWED`/`TEACHER_REVIEWED` 时，库里若还留着这两行，
   `ALTER` 之后它们会被读成新词表里同位置的值（`PARSING`/`AWAITING_REVIEW`）——一种没人提交过的状态。所以 `upgrade()`
   的第一条语句是 `UPDATE ... SET status = 'SUBMITTED' WHERE status IN (...)`，先把数据搬到旧词表也表达得了的取值再改列。
   同理，`sa.Enum(*STATUS_NEW)` 的元组顺序必须与 `ReportStatus` 的声明顺序一致，错一项就是静默错值；
   `test_data_models.py::test_migration_enum_word_table_matches_the_model_order` 逐位比对拦住它——测试库用 SQLite，
   ENUM 存成 VARCHAR，库里检不出错位。给可空列加 `NOT NULL` 也一样：先建可空 → `UPDATE` 回填 → 再
   `alter_column(nullable=False)`，直接加会让存量行写不进默认值（#10 的 `claimed_at` 同款处理）。
3. **新增业务模块的 `models.py` 必须同时在 `alembic/env.py` 补一行导入。** 只有被导入的模型才参与 autogenerate，
   漏导入的表现是"迁移成功但库里没有这张表"。`tests/test_data_models.py::test_metadata_covers_every_module_model`
   直接读 `env.py` 源码拦住它。

`alembic/` 不进 ruff 与 mypy 的目标范围：autogenerate 生成的 `sa.Column(...)` 行普遍超过 100 字符，
格式化后会把每次生成的 diff 变成排版噪声。若将来把 `alembic/` 纳入检查，需要长行时用局部
`# noqa: E501` 豁免，不要为此放开全局配置。

`UTCDateTime` 在迁移里渲染成 `UTCDateTime()` 依赖 `env.py::render_item`；注意它的返回值语义——
返回 `False` 才是"用默认渲染"，返回 `None` 会把整个 `create_table` 的参数渲染成空表。

## 7. 下游接缝

| 任务 | 需要动的地方 | 约定 |
|---|---|---|
| #6 认证权限 | 已交付：`auth_sessions`（会话）、`user_role_changes` + `operation_logs`（留痕）；判定入口在 `core/security.py` 与 `api/deps.py` | 会话表不与 `users` 混用；角色变更只写 `user_role_changes`，不覆盖历史 |
| #7 课程与名单 | `class_students` 的 upsert + `REMOVED` 语义；名单变更写 `operation_logs` | 移出是状态变化，不是删行 |
| #8 文件服务 | 已交付：`files`（元数据 + 可见范围 + 状态）与 `235951d8cbb9`，同批给 `experiment_materials.file_id`、`grade_exports.file_id`、`ai_evidences.file_id` 补了外键与索引；读取判定入口是 `FileService.readable`，签名地址由 `core/storage.py` 生成 | 字节只在网关，库里的 `storage_key` 是随机 UUID 路径、与文件名无关；业务表只存 `file_id`，不要复制 `name`/`size_bytes`。`PENDING` 行不可取用（409 `FILE_NOT_READY`），删除保护靠 `file_id` 反查 |
| #9 报告状态机 | 已交付（`b7e91f4d2a6c`）：`reports.status` 八值定稿并加 `parse_attempts`/`import_batch_id`，`report_versions` 加 `updated_at`（草稿合并窗口）与 `file_id`（导入原件），新建 `report_anomalies` + `report_import_batches`/`report_import_items` | `status` 只表达线性流程，异常一律是 `report_anomalies` 上的标记，AI 评阅进度与教师结论不进报告状态；状态推进全靠带条件的 `UPDATE`，取值与流转见规范第 13.1 节 |
| #11 文件解析 | 未新增表：导入版本以 `report_versions.file_id` 存原件、`content` 为 `{}`、`reports.source=IMPORTED`；解析器按来源登记在 `modules/reports/parsing.py` | 回填 `content` 之后才算"解析完成"；#9 积压的 `REPORT_PARSE_UNWIRED` 异常靠教师的"重新解析"入口补算，不需要数据回填脚本 |
| #10 异步与进度 | 已交付，**未新增表也未加迁移**：`ai_review_jobs.status/stage/progress/total/succeeded/failed/celery_task_id` 承载批次聚合，`ai_review_job_items` 的 `(status, attempts, error_code)` 是行状态机，`report_version` 在受理时钉死提交版本（评阅中途重交不影响这一批） | 进度事件名与第 9 节 SSE 契约一致；重试看 `attempts`，不看 `updated_at`——恢复时会保留次数只退状态 |
| #12 AI 适配层 | 供应商、模型、token 与成本目前不入库 | 落库时新增独立调用日志表，不塞进 `ai_results` |
| #16 评阅与确认 | `teacher_reviews`、`teacher_dimension_scores`、`score_changes` | 最终分只在 `CONFIRMED` 后写入 `total_score` |
| #14/#15 证据与不确定项 | 第 4 节字段；取值与出参见 [evidence-schema.md](evidence-schema.md) | 形态扩展需 #29 确认示例 |
| #16 成绩发布 | `grade_publication_items.total_score` 是发布快照 | 已发布成绩不随后续改分变化 |
| #17 成绩分析与导出 | 已交付（`6b39d1c7f4a2`）：`grade_publication_items.review_id`（→ `teacher_reviews`，RESTRICT，带索引）把快照钉到产生它的那次确认复核；`grade_exports.include_comments` / `attempts` 让请求口径与重试预算活到重启之后 | 维度分与批语一律经 `review_id` 取，不再按报告猜"最新一次复核"；历史行由迁移按"最新一次 `CONFIRMED`"回填，找不到留 `NULL`（不编）。统计与导出共用 `GradeService._effective_rows`：只取 `PUBLISHED` 批次、同报告取最新发布，口径定义在 `grades/stats.py` 并随响应回显 |
