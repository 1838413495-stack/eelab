# EELab — 电子信息实验智能辅助评阅系统

面向高校电子信息类实验课程（模拟电子技术、数字电子技术等）的智能化实验报告编写与辅助评阅平台，覆盖实验任务发布、报告模板生成、学生在线编写、统一提交管理、多模态智能分析、教师复核批阅与成绩反馈的完整业务闭环。

**人工智能辅助评阅 · 教师主导评价 · 评价过程有据可查** —— AI 提供建议分数、评价理由与原始证据，教师保留修改、确认与发布成绩的最终权限。

## 项目状态

后端工程骨架与统一接口规范（issue #4）已落地：`backend/` 提供 FastAPI 模块化单体基座、统一响应与错误契约、健康检查、Alembic 与 Celery 接缝，接口契约见 `docs/`。
部署与运维基线（issue #18 · P0 收口）已落地：`deploy/` 一键拉起 MySQL/Redis/SeaweedFS 对象存储/迁移/API/Worker/Nginx 开发环境，区分开发与生产两层，并配齐备份恢复与规模基线脚本。
后端已交付 #5 数据模型、#6 认证与角色权限、#8 文件服务（上传策略与签名地址）、#10 评阅任务队列与 SSE 进度；前端设计系统与 Ant Design 主题（issue #33）已作为独立交付就绪，接入方式见 `docs/design-system.md`。
正式前端、课程与报告业务接口、AI 评阅实现（#11–#15）尚未开始。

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
├── frontend/   # React 前端（学生 / 教师 / 管理员端）—— 待开发
├── design/     # 三端设计 token、AntD 主题与组件预览 —— 已就绪（issue #33）
├── backend/    # FastAPI 业务服务 —— 骨架与接口契约已就绪（issue #4）
├── ai/         # AI 适配层与评阅服务模块 —— 待开发
├── deploy/     # Docker Compose / Nginx 部署配置 —— 编排、存储与备份基线已就绪（issue #18）
├── docs/       # 建设目标、技术选型、接口规范与契约快照
└── site/       # 项目门户站点（Qoder Sites 托管）
```

## 建设原则

教学需求优先 · 教师主导评价 · 证据可追溯 · 尊重实验差异 · 结构灵活可扩展 · 系统架构简洁 · 数据安全可靠