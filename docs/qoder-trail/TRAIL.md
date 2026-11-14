# 留痕条目流

格式与能力边界见 [README.md](README.md)。本文件 **append-only**：历史条目不修改、不复用编号，写错了追加更正条目。

条目引用一次具体的会话导出快照；导出发生在条目落地之前，因此条目自身所在的 commit 不计入 `export.records`。

---

## T0001 · 留痕工具链落地

```yaml
id: T0001
ts: 2026-11-14T09:32:44Z
line: B
issue: null
refs: [2, 43, 51]
phase: dev
intent: 为 B 线建立可被第三方抽查的 Qoder 使用过程证据，先做会话导出与条目格式
session: f5bc53e7-b37a-4d03-897e-fcb2054289f8
export:
  records: 316
  chain: 0c6f486e287c75ad17d31d81325889c21cee14ec6d0453ded07e89c5c04653c3
  prompts: 10
  toolCalls: 81
outputs:
  - scripts/qoder_session_export.py
  - docs/qoder-trail/README.md
  - docs/qoder-trail/TRAIL.md
  - docs/qoder-trail/sessions/f5bc53e7-b37a-4d03-897e-fcb2054289f8.skeleton.jsonl
  - docs/qoder-trail/sessions/f5bc53e7-b37a-4d03-897e-fcb2054289f8.summary.md
verify:
  - cmd: python scripts/qoder_session_export.py --session f5bc53e7-b37a-4d03-897e-fcb2054289f8
    result: 生成 316 条骨架，链指纹与 export.chain 一致
  - cmd: python scripts/qoder_trail_check.py --root .
    result: 本条目作为首个被测样本通过全部规则
  - cmd: 同一导出命令连续执行两次写入不同目录后 diff
    result: 字节一致，默认模式具备确定性
  - cmd: 对 sessions 目录下的骨架与摘要扫描 gh / github_pat / AKIA / sk- / JWT / PEM / Bearer / password 形态
    result: 零命中；本轮 7 次工具失败均为 shell 环境问题，不含凭据
judgment:
  - AI 首版按 Node 实现导出器，本机确认无 node.exe（PATH、Program Files、nvm/volta/fnm、AppData 均无）后改判 Python 标准库实现，与 backend/scripts 约定一致
  - AI 曾断言 assistant.thinking.signature 可作 API 侧来源证据；实测 66 个 thinking 块该字段恒为空串，结论撤回，签名逻辑从导出器移除并在 README 写入能力边界
  - AI 初版提案自建 sha256 哈希链，查证 Qoder 转录已自带 uuid/parentUuid 父子链后判定为多余，降为不实现
  - 定稿改为沿用后端线既有的 issue↔PR↔四段正文约定，只补三项 Qoder 专属证据，避免与 issue 体系形成平行账本
  - 条目锚点从"对应单个 commit"改为"对应一个 PR + 可选 commit 列表"，消除条目自引用其所在 commit 的悖论
pr: null
commits: []
receipt: null
```

本次会话同时完成了仓库现状勘察：确认 B 线 11 项任务未开工、`frontend/` 目录不存在、后端 #8/#9/#10 合入的是模型与迁移而非可调用端点（`docs/api/openapi.json` 仅 9 个 path），据此确定 #19 须按 `docs/api-contract-draft.md` 契约先行并自带 mock 层。

已知阻塞：本机无 Node 运行时，#19 的 Vite 工程无法启动，需先安装 Node LTS 或改用 Docker。

---

## T0002 · 留痕校验器与 CI

```yaml
id: T0002
ts: 2026-11-14T09:43:23Z
line: B
issue: null
refs: [2, 43, 51]
phase: dev
intent: 把 README 第 8 节的七条规则变成可执行校验，并接入按路径隔离的 CI
session: f5bc53e7-b37a-4d03-897e-fcb2054289f8
export:
  records: 421
  chain: 98d0a7e66ac6489ae093f6392684a8ca9fc07c4960af0afadfe0e3a62480c08f
  prompts: 11
  toolCalls: 112
outputs:
  - scripts/qoder_trail_check.py
  - .github/workflows/qoder-trail.yml
  - docs/qoder-trail/README.md
  - docs/qoder-trail/TRAIL.md
verify:
  - cmd: python scripts/qoder_trail_check.py --root .
    result: 条目 2，错误 0，T0001 在前缀语义下对新骨架仍然通过
  - cmd: 改动 sessions 骨架中任一条记录的任一字段后重跑校验
    result: 规则2 报链指纹不符，退出码 1
  - cmd: 往骨架里插入一个 preview 字段后重跑校验
    result: 规则7 命中，退出码 1
  - cmd: 把一个条目的 records 改成超过骨架行数
    result: 规则2 报 records 不在骨架之内，退出码 1
  - cmd: python scripts/qoder_trail_check.py --root . --since 70f07375ebb404a910d81116114a1bff0477d294 --until 43b29627f5577d5ab4164082901093a554211d50
    result: 规则6 对 A 线 5 个历史提交报"缺 Qoder-Trail trailer"告警，错误 0，退出码 0
judgment:
  - 原设计"一个 commit 一条留痕 + 全量链指纹"在同一会话跨多个条目时自相矛盾：追加 T0002 需重导出，会覆盖 T0001 引用的那份骨架。改判为前缀折叠语义——条目锚定前 N 条的指纹，实测前 316 条精确复现 T0001 冻结值而 315 与 317 均不符，历史条目因此永不失效
  - 首版校验器把 TRAIL.md 里的 `<占位符>.skeleton.jsonl` 截成伪路径，产生两条误报；规则收窄为只校验带目录分隔的路径，并把条目内所有 verify.cmd 换成可直接执行的真命令
  - 删除了 --allow-missing-trailers 逃生门：规则6 对"缺 trailer"本就只告警，该标志永远不会触发，属死代码
  - 规则6 在 --since/--until 不可解析时选择跳过而不是退化为扫全历史，否则新建分支push 会为几十个历史提交刷告警
  - 用真实 SHA 跑规则6 才暴露首版死路径：`git cat-file -e` 成功时不写 stdout，原判据 `bool(输出)` 恒为 False，CI 里 trailer 校验会静默跳过而不报错。改为判退出码——这类只在 runner 上执行的代码，本地不喂一对真 SHA 就永远发现不了
  - 明确 CI 的能力边界：runner 上没有本机转录，该步骤只能证明"条目与其引用的导出快照同源"，不能证明"这台机器跑过那次会话"，此句写进 workflow 注释以免日后被过度解读
pr: null
commits: []
receipt: null
```

配套改动：README 第 4 节补 `receipt` 字段、第 8 节规则 2/4/5 按实现口径改写、第 9 节增加"活跃会话指纹必然领先于仓库快照"的抽查提示。
