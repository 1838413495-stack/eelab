# EELab — 电子信息实验智能辅助评阅系统

面向高校电子信息类实验课程（模拟电子技术、数字电子技术等）的智能化实验报告编写与辅助评阅平台，覆盖实验任务发布、报告模板生成、学生在线编写、统一提交管理、多模态智能分析、教师复核批阅与成绩反馈的完整业务闭环。

**人工智能辅助评阅 · 教师主导评价 · 评价过程有据可查** —— AI 提供建议分数、评价理由与原始证据，教师保留修改、确认与发布成绩的最终权限。

## 项目状态

后端业务模块已全部挂载（`/api/v1/meta` 现值为准）：auth、users、teaching、experiments、reports、
ai_review、review、grades、files、audit——43 张表、可重放迁移，OpenAPI 契约快照由 CI 钉住。
前端三端已交付：学生（任务/要求/撰写/提交）、教师（任务与模板、量规、批阅、成绩发布、提交管理、进度）、
管理员（账号与教学组织、操作记录、异步任务进度）；产品首页 `/` 已随应用交付（未登录可看，登录后同一入口变「进入工作台」），
规范见 `docs/design-system.md` 第 8.2 节；设计系统与 Ant Design 主题（issue #33）接入方式见同一文档。部署与运维基线见 `deploy/README.md`（issue #18）。

真实服务闭环验收（2026-11-23，compose 栈 + 关闭 mock）：

- 三角色走通「任务发布 → 报告编写/附件上传 → 提交/解析 → AI 评阅 → 教师确认 → 成绩发布/查看」，
  浏览器侧零 4xx/5xx；异常与重试路径覆盖上传失败（415 策略拒绝）、解析失败（PARSE_FAILED → 处置）、
  评阅失败（FAILED + error_code 显式呈现，resume 重放）。
- 前端开发依赖 npm audit 零告警；登录首屏 JS 传输 643 kB → 294.54 kB（路由懒加载 + msw 移出产物 +
  三端外壳懒加载）。2026-11-25 实测首屏传输（html + 入口 + vendor-react + css，不含品牌图）：
  `/login` 299.58 kB，产品首页 `/` 313.71 kB（多下载首页块 JS 8.85 kB + CSS 5.27 kB）；
  入口块 541.64 kB raw / 182.26 kB gzip 仍低于 `chunkSizeWarningLimit` 600 kB（阈值未抬，构建零超大块警告）；
  测量口径与分包细节见 `frontend/README.md` 第 7 节。
- 19 个页面 axe 无障碍违规清零（目标集见 `frontend/e2e/a11y.spec.ts`，含产品首页 `/` 与成绩分析入口）；
  `frontend/e2e/` 存有 8 张 Playwright 视觉基线（win32，按真实后端 seed 重出）。2026-11-25 复验 e2e 27/27 通过、
  单元测试 317 项通过；基线依赖本机栈与 seed，CI 不跑 Playwright（见 `docs/design-system.md` 第 13 节）。

尚未收口：**#72** 真实 AI 供应商联调与成本核算（开发态以 seed 的 AI 结果走通教师侧）。

## 文档

| 文档 | 用途 |
|---|---|
| [docs/project-spec.md](docs/project-spec.md) | 系统建设目标与技术选型 |
| [docs/backend-architecture.md](docs/backend-architecture.md) | 后端架构、模块边界与工程约定 |
| [docs/api-conventions.md](docs/api-conventions.md) | REST 接口规范（信封、错误码、分页、SSE 预留） |
| [docs/api-contract-draft.md](docs/api-contract-draft.md) | 各模块端点契约草案 v0 |
| [docs/data-model.md](docs/data-model.md) | 数据模型基线：表清单、JSON 白名单、迁移规则与下游接缝 |
| [docs/design-system.md](docs/design-system.md) | 三端设计系统、Ant Design 主题、组件状态与可访问性基线 |
| [docs/error-codes.md](docs/error-codes.md) | 错误码登记与命名规则 |
| [docs/api/openapi.json](docs/api/openapi.json) | 自动生成的 OpenAPI 契约快照 |
| [deploy/README.md](deploy/README.md) | 本地一键拉起、存储契约、备份恢复与规模基线 |

## 业务闭环

```
实验任务发布 → 报告模板生成 → 学生报告编写 → 统一提交管理 → 多模态智能分析 → 教师复核确认 → 成绩反馈与教学分析
```

## 核心建设目标

1. **实验任务与报告模板智能化管理** — AI 从课件与指导材料中提取实验要求，生成结构化任务与报告模板草案，教师审核确认后下发。
2. **便捷规范的学生报告编写** — 以 Tiptap 为核心的结构化编辑器，支持公式、代码、数据表格、电路图与波形图片，自动组织章节与统一排版。
3. **报告统一提交与管理** — 在线提交与单份/批量导入并存，记录版本、状态与评阅进度，集中处理异常报告。
4. **面向电子电路实验的多模态智能分析** — 综合文字、公式、数据表格、电路图与仿真波形图片，提取可核查证据；无法可靠判断的内容显式标注不确定性。
5. **灵活可解释的辅助评阅体系** — 教师可自定义评分维度、权重与检查项，形成独立量规；建议分数关联报告原始证据。
6. **教师主导的批阅与复核机制** — 逐项完整复核 / 重点疑点复核双模式，保留修改记录，成绩经教师确认后发布。
7. **成绩反馈与教学数据管理** — 成绩汇总导出、维度表现分析、共性问题归纳，支撑教学改进。
8. **规范权限与教学数据管理** — 学生 / 教师 / 管理员三类角色，保留历史版本与操作记录，保障数据安全可追溯。

## 默认评价维度

| 评价维度 | 默认权重 |
|---|---:|
| 原理掌握与方案设计 | 25% |
| 实验实施与数据完整性 | 25% |
| 结果分析与问题解决 | 20% |
| 综合应用与工程实践 | 15% |
| 报告规范与科学表达 | 15% |

教师可按实验教学目标自由调整维度、权重、评价标准与检查项目，形成适用于不同实验任务的独立评分量规。

## 技术栈（摘要）

- **前端**：React + TypeScript · Vite · Ant Design · Zustand + TanStack Query · Tiptap · KaTeX · CodeMirror 6 · Apache ECharts · PDF.js
- **后端**：Python FastAPI · Pydantic · SQLAlchemy 2 · Alembic
- **数据与存储**：MySQL 8.4 LTS · Redis · S3 兼容对象存储（当前实现 SeaweedFS，选型变更见 docs/project-spec.md §四）
- **异步任务**：Celery（批量报告解析与 AI 评阅）
- **AI 与分析**：商业多模态大模型 API（统一适配层）· Docling + PyMuPDF · PaddleOCR · NumPy + SymPy
- **部署与工程**：Nginx · Docker Compose · Git + GitHub

完整选型与技术方案见 [docs/project-spec.md](docs/project-spec.md)。

## 仓库结构

```
eelab/
├── frontend/   # React 前端（学生 / 教师 / 管理员端）—— 已交付，真实服务闭环验收通过
├── design/     # 三端设计 token、AntD 主题与组件预览 —— 已就绪（issue #33）
├── backend/    # FastAPI 业务服务 —— 十个模块全挂载（含 AI 适配层与评阅编排）
├── deploy/     # Docker Compose / Nginx 部署配置 —— 编排、存储、备份与演练脚本
├── docs/       # 建设目标、技术选型、接口规范与契约快照
└── site/       # 项目门户站点（Qoder Sites 托管）
```

## 建设原则

教学需求优先 · 教师主导评价 · 证据可追溯 · 尊重实验差异 · 结构灵活可扩展 · 系统架构简洁 · 数据安全可靠