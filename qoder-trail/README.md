# Qoder 留痕规范

本目录记录 `eelab` 在 2026 Qoder 高效创造力大赛中「开发与部署均由 Qoder 完成」的过程证据。它不是开发日志，而是一份**可被第三方抽查的证据包**：每条留痕条目都要能落到一个具体的会话导出、一个 commit 或一个 PR 上。

维护人：成员B-应用前端。覆盖范围：B 线 11 项任务（#19–#32 中标注 `成员B-应用前端` 者）与 Qoder Sites 部署。

## 1. 与既有约定的关系

本项目已经有一套由后端线（issue #1/#4/#8/#9）跑通的过程约定，本规范**沿用而不另起炉灶**：

| 既有约定 | 本规范的用法 |
|---|---|
| issue ↔ branch ↔ PR 绑定 | 条目用 `issue` 字段挂在同一棵任务树上，不自造任务编号 |
| PR 正文四段（Summary / 与 issue 的差异 / Test plan / 验收对照） | 保持不变，条目只做索引，不复述 PR 内容 |
| 「与 issue 的差异，需要评审确认」 | 上升为条目的必填字段 `judgment` |
| 文档回写 + `export_openapi.py --check` 契约快照 | 并列增加留痕条目校验 |

**留痕条目不复述 PR**：PR 说明"做了什么、验了什么"，条目补充"用 Qoder 的哪次会话做的、人做了哪些取舍"。两者锚点一致但职责不同。

## 2. 目录结构

```
qoder-trail/                    # 留痕包，规范 + 条目 + 证据 + 查看工具自包含在这一层
├── README.md                 # 本规范
├── TRAIL.md                  # 条目流，append-only，不改写历史条目
├── sessions/                 # 会话导出骨架（由 qoder_session_export.py 生成）
│   ├── <sessionId>.skeleton.jsonl
│   └── <sessionId>.summary.md
├── receipts/                 # 部署与外部回执，字段口径见 receipts/README.md
│   ├── README.md             # 回执命名与必填字段
│   └── sites-<YYYYMMDD>.json  # Qoder Sites 发布：站点名、operation id、预览 URL、时间戳
├── qoder_session_export.py   # 导出会话骨架、算链指纹
└── qoder_trail_check.py      # 第 8 节七条规则的校验器
```

`scripts/qoder_session_export.py` 与 `scripts/qoder_trail_check.py` 是指向上面两个脚本的转发口，`scripts/` 之外不再有留痕相关文件。保留转发口的原因：T0001/T0002 的 `outputs` 与 `verify.cmd` 里写死了 `scripts/...` 路径，而条目流不许回改，删掉入口就等于让已落账的验证命令跑不起来。同理，校验器规则 4 把旧前缀 `docs/qoder-trail/` 换算到本目录。这两处只服务于已入账的历史条目，**新条目一律写 `qoder-trail/` 下的真路径**。

## 3. 证据分层与能力边界

三层各证一件事，**任何单层都不足以单独成立**：

| 层 | 载体 | 能证明 | 不能证明 |
|---|---|---|---|
| 结构层 | `sessions/*.skeleton.jsonl` | 会话内事件的先后、父子链、导出时刻的内容指纹 | 代码由 AI 生成；本地文件的最终状态 |
| 外部锚点层 | git、PR `created_at`、CI run 日志、Sites 回执 | 何时进入仓库、由哪条流水线产出 | 是否有手写完再补记录 |
| 声明层 | `TRAIL.md` 条目 | 意图、取舍、下一步 | 以上任何一项（它只是自我声明） |

必须写进作品帖的三条诚实边界：

1. Qoder 转录的 `thinking.signature` 实测恒为空串，**不携带服务端签名**。可信度来自父子链与外部锚点，不来自签名。
2. 会话日志在本机、由用户持有，导出前的原始文件可被修改。导出文件的链指纹只能保证"导出之后未被改动"。
3. 未送达模型的本地动作在转录中不可见，因此"转录 + git + CI"交叉是必要而非可选。

## 4. 条目格式

一条 = 一个 fenced yaml 块 + 若干行说明。yaml 块是机器真相，散文是人读的。

```yaml
id: T0001                      # 全局递增，commit trailer 引用它
ts: 2026-11-14T09:31:16Z       # UTC，取会话导出时刻
line: B                        # A 平台与智能 / B 应用前端 / C 设计与视觉
issue: 19                      # 主归属 issue；元工作填 null
refs: [2, 43]                  # 其余相关 issue / PR 编号
phase: dev                     # dev | review | deploy | fix | spike
intent: 为 B 线搭好可审计的会话导出与条目格式
session: f5bc53e7-b37a-4d03-897e-fcb2054289f8
export:                        # 绑定到一次具体导出，避免增长中的会话导致漂移
  records: 316                 # 锚定骨架的前 N 条，而非整份文件：一条会话可承载多个条目
  chain: b39b7aa1b57dd81ca9cfc0561aafd4b4a8eb39eb8a1b744939ea1648513f1184
  prompts: 10
  toolCalls: 79
outputs:                       # 实际落盘的文件、端点或页面
  - qoder-trail/qoder_session_export.py
verify:                        # 必须可重跑，命令 + 实测结果
  - cmd: python qoder-trail/qoder_session_export.py --verify qoder-trail/sessions/<id>.skeleton.jsonl
    result: 链指纹与 export.chain 一致
judgment:                      # 人对 AI 产出的取舍，必填；无取舍就写"无"
  - AI 先按 Node 实现导出器，本机无 node 运行时，改判为 Python 标准库实现
pr: null                       # 关联 PR；未开 PR 填 null
commits: []                    # 本次会话产出、且不在同一 PR 内的 commit 短 SHA
receipt: null                  # phase=deploy 时必填，指向 receipts/ 下的回执文件
```

字段规则：

- `id` 永不复用，历史条目**只追加不修改**。写错了就追加一条更正条目并 `refs` 指回。
- `pr` 与 `commits` 只写条目落地那一刻已存在的锚点。条目先于 PR 落地时**不回改旧条目**，改由后续条目带上 PR 编号与此前 commit 的短 SHA，把链补上——宁可多一条条目，也不要让已入账的条目变成会动的东西。
- `export.chain` 是骨架**前 `records` 条记录**的折叠指纹。会话是活的，条目落地前跑一次导出并冻结这四个数字；此后不追改。同一条会话的后续条目引用同一份骨架文件、写更大的 `records`，前缀指纹不受影响，因此历史条目永远有效。
- `verify` 至少一项，且必须是别人克隆仓库后能直接执行的命令。写不出可重跑命令的验证不算验证。
- `judgment` 是本规范存在的理由：它记录的是人的判断，包括**驳回 AI 产出**的部分。空着等于承认没有审阅。
- `phase: deploy` 的条目必须带 `receipts/` 里的一个回执文件。

## 5. commit trailer

每个由 Qoder 会话产出的 commit 追加两行 trailer：

```bash
git commit -m "frontend: 落地 Vite 工程骨架与请求层（#19）" \
  -m "$(git interpret-trailers --trailer 'Qoder-Session: f5bc53e7-b37a-4d03-897e-fcb2054289f8' \
                            --trailer 'Qoder-Trail: T0002')"
```

一条会话可能对应多个 commit，一个条目也可覆盖多个 commit（通过 `commits` 或 `pr`）。但**每个带 `Qoder-Trail` 的 commit 必须能在 `TRAIL.md` 里找到对应条目**。

## 6. 一次任务的标准动作

1. 在 Qoder 里开工，保留 Plan 模式产出的计划文件。
2. 任务收口时跑 `python qoder-trail/qoder_session_export.py --session <uuid>`（**不带 `--preview`**）。
3. 用导出 JSON 里的真实数字填一条 `TRAIL.md` 条目。
4. commit 带 `Qoder-Session` / `Qoder-Trail` trailer。
5. PR 按后端线四段格式写正文，尾注追加 `留痕：T000N`。
6. 部署后把 Sites 回执落进 `receipts/`，补一条 `phase: deploy` 条目；字段与命名按 [receipts/README.md](receipts/README.md)，没有真回执就不写 deploy 条目。

## 7. 脱敏红线

- 默认导出**不含正文**，只含 sha256 与结构。`--preview` 会把提示前 160 字与工具输出摘要写进文件，**仅限本地调试，不得提交**。
- 永不提交：`.env` 及任何真实密钥、学生报告原文与学号、教师批注原件、模型网关地址与 token。
- 导出器内置八类密钥模式过滤（GitHub token / PAT / AWS / Slack / OpenAI / JWT / PEM / `password=` 形态），但过滤器是兜底而不是许可：**提交前人工过一遍 `sessions/*.jsonl`**。
- 明文只出现在结构类字段（`cwd`、`directories`、附件 `snapshot`、`result` 的 `command`/`query`/`url`/`title`/`filePath`），所以路径脱敏也只做这几处：仓库外绝对路径、上溯路径、家目录一律落为 `[REDACTED:external]` / `[REDACTED:home]`，主机名落为 `host-<sha256前12位>`。判定是结构性的（和 `cwd` 众数推出的仓库根比前缀），仓库内路径原样保留。
- 需要按名字额外擦除时，清单放在仓库之外：环境变量 `TRAIL_SCRUB_NAMES`（逗号分隔）或 `~/.qoder-cn/trail-scrub.txt` 每行一条。清单不进仓库，否则脱敏规则本身就成了被脱敏对象的广告。
- `TRAIL.md` 里的 `judgment` 描述取舍时，不要粘贴被驳回的原始提示原文，用提示的 sha256 前 12 位引用。条目正文同样不得点名本仓库之外的其他项目。

## 8. 校验

CI（`.github/workflows/qoder-trail.yml`，路径限定 `qoder-trail/**` + `scripts/qoder_*.py` + `frontend/**`，不干扰 A 线）检查：

1. `TRAIL.md` 每个 yaml 块字段齐全、`id` 唯一且递增。
2. `export` 与对应 `sessions/*.skeleton.jsonl` 的前 `records` 条重算结果一致：链指纹、人类提示数、工具调用数三项都对得上。
3. `session` 引用的导出文件存在。
4. `outputs[]` 与 `verify[].cmd` 中出现的仓库内路径必须存在（只校验带目录分隔的路径，`<占位符>` 不参与）。
5. `phase: deploy` 的条目必须给出 `receipt`，且该回执文件存在。
6. 本次 PR 新增 commit 的 `Qoder-Trail` trailer 都能解析到条目 `id`。
7. `sessions/*.skeleton.jsonl` 未命中密钥模式，且不含 `"preview"` 字段。

## 9. 抽查路径

给评审的四步：

```bash
python qoder-trail/qoder_session_export.py --list       # 看本机有哪些会话
python qoder-trail/qoder_session_export.py --session <uuid> # 重新生成骨架
python qoder-trail/qoder_session_export.py --verify qoder-trail/sessions/<uuid>.skeleton.jsonl
git log --format='%h %s%n%-(trailers:key=Qoder-Trail)'  # trailer 反查条目
```

第 2、3 步的链指纹一致，说明条目引用的会话结构与仓库里那份同源；再挑一个 `Qoder-Trail: T000N` 对应的 PR，把它的 diff 与条目 `outputs` 对照。

注意第 2 步只对**已结束**的会话可复现：仍在进行的会话，转录会随对话增长，本机指纹必然领先于仓库里已提交的骨架。比对基准始终是提交进仓库的那份，而不是你本机的实时转录。
