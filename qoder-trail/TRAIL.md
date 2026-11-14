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

---

## T0003 · 更正 T0001 的现状勘察前提

```yaml
id: T0003
ts: 2026-11-14T10:07:44Z
line: B
issue: 19
refs: [T0001, 52]
phase: fix
intent: 更正 T0001 末尾"仓库现状勘察"里已过时的前提——后端真实端点已在 main 上，#19 的 mock 层按模块决定而不是整包自造
session: df3383fb-83f3-4b0e-bdef-b86bbe6237ef
export:
  records: 97
  chain: bb56002b3a0b10ad083d69a63ee2c4743246a0590479072ed5185f735eb24fed
  prompts: 1
  toolCalls: 30
outputs:
  - docs/qoder-trail/TRAIL.md
  - docs/qoder-trail/sessions/df3383fb-83f3-4b0e-bdef-b86bbe6237ef.skeleton.jsonl
  - docs/qoder-trail/sessions/df3383fb-83f3-4b0e-bdef-b86bbe6237ef.summary.md
verify:
  - cmd: python scripts/qoder_session_export.py --verify docs/qoder-trail/sessions/df3383fb-83f3-4b0e-bdef-b86bbe6237ef.skeleton.jsonl
    result: 链指纹与 export.chain 一致
  - cmd: git log -1 --format=%cI 0ecdba3
    result: 2026-11-14T17:40:54+08:00，即 PR #52 的 mergedAt 09:40:54Z，比 T0001 的 ts 09:32:44Z 晚 8 分钟
  - cmd: python -c "import json,subprocess;print(len(json.loads(subprocess.run(['git','show','43b2962:docs/api/openapi.json'],capture_output=True).stdout)['paths']))"
    result: 9，T0001 勘察时刻的取值，当时为真
  - cmd: python -c "import json;d=json.load(open('docs/api/openapi.json',encoding='utf-8'));print(len(d['paths']),sorted({p.split('/')[3] for p in d['paths'] if p.startswith('/api/v1/')}))"
    result: 35 与 ai-reviews/auth/files/meta/reports/users，experiments、grades、teaching、reviews 四个模块零端点
  - cmd: python scripts/qoder_trail_check.py --root .
    result: 条目 3，错误 0，T0001 与 T0002 的前缀指纹不受影响
judgment:
  - 按 README 第 4 节的 append-only 规矩不回改 T0001：它的"仅 9 个 path"在其 ts 时刻是真值，#52 在 8 分钟后才合入 main；回改会让历史条目失去可核验性，并给评审留下"条目会随仓库一起被改"的印象
  - 结论由"contract 先行 + mock 层"整包自造下调为按模块决定：auth、users、files、reports、ai-reviews 直接打真端点，experiments、grades、teaching、reviews 才自带 mock
  - "缺哪些"以 `docs/api/openapi.json` 与 `docs/api-contract-draft.md` 的路径比对为准，不按 PR 标题或印象判断：契约列了 10 个 v1 模块、main 落地 6 个，四个整模块之外还散着 ai-reviews/rubrics、grades/exports、files/{file_id}、users/import 等零散缺口
  - reviews 模块（教师批阅工作台队列）缺席要在 #19 里按 mock 处理，不能因为"报告端点已可用"就当成后端已做完
  - 本条目锚定本次会话 df3383fb 而不是 f5bc53e7 的更大前缀：更正动作发生在本次会话，引用旧会话骨架会让这件事没有对应转录
  - T0001 的"已知阻塞：本机无 Node 运行时"不随本条目更正，复核后仍然成立
pr: null
commits: []
receipt: null
```

这条更正改变的是 #19 的实现范围，不是它的验收口径：请求层仍按 `docs/api-contract-draft.md` 写，但 mock 只补 main 上确实没有的四个模块与零散缺口。判据取自仓库内两份文件的路径差集，评审克隆后可直接重跑 verify 里的四条命令复现 9 → 35 与缺席模块清单。

---

## T0004 · 留痕包收进仓库根的单目录

```yaml
id: T0004
ts: 2026-11-14T10:23:17Z
line: B
issue: null
refs: [T0001, T0002, T0003]
phase: dev
intent: 把规范、条目流、会话骨架和查看脚本收进仓库根 qoder-trail/ 一个自包含目录，交付大赛"开发与部署均由 Qoder 完成"的证据时整包可取
session: df3383fb-83f3-4b0e-bdef-b86bbe6237ef
export:
  records: 267
  chain: 6a39fb4bca50056ba567920121c30cfad6002997d8121d66645d37e56b84951a
  prompts: 3
  toolCalls: 84
outputs:
  - qoder-trail/README.md
  - qoder-trail/TRAIL.md
  - qoder-trail/qoder_session_export.py
  - qoder-trail/qoder_trail_check.py
  - qoder-trail/sessions/df3383fb-83f3-4b0e-bdef-b86bbe6237ef.skeleton.jsonl
  - qoder-trail/sessions/df3383fb-83f3-4b0e-bdef-b86bbe6237ef.summary.md
  - scripts/qoder_session_export.py
  - scripts/qoder_trail_check.py
  - .github/workflows/qoder-trail.yml
verify:
  - cmd: python qoder-trail/qoder_trail_check.py --root .
    result: 条目 4，错误 0，告警 1（规则6 本地跳过）
  - cmd: python scripts/qoder_trail_check.py --root .
    result: 旧入口转发到新位置，输出与上一条一致，历史条目的 scripts/ 命令克隆后仍可执行
  - cmd: python qoder-trail/qoder_session_export.py --verify qoder-trail/sessions/f5bc53e7-b37a-4d03-897e-fcb2054289f8.skeleton.jsonl
    result: 记录 421 条、链指纹 98d0a7e66ac6489a…，与 T0002 冻结值相同，搬家未改动已入账骨架的字节
  - cmd: python qoder-trail/qoder_session_export.py --verify qoder-trail/sessions/df3383fb-83f3-4b0e-bdef-b86bbe6237ef.skeleton.jsonl
    result: 记录 267 条、链指纹与本条目 export.chain 一致
  - cmd: python -c "import os;print(os.path.isdir('docs/qoder-trail'),os.path.isfile('qoder-trail/TRAIL.md'))"
    result: False True，旧目录确实没了而校验仍 0 错误，说明历史条目靠的是规则4 前缀换算，不是旧目录残留
judgment:
  - 搬家只动路径不动内容：三份已入账骨架一律不重导出。重导出 f5bc53e7 会把骨架从 421 条涨到 977 条并改写已入账证据，而前缀语义本来就不需要它涨，故明确不做
  - 保留 `scripts/` 下两个转发口，而不是回改 T0001/T0002 里的 `scripts/qoder_*.py`：条目流 append-only 是第 4 节的硬约束，删入口的代价是已落账的 verify 命令从此跑不起来，代价大于两个 12 行文件
  - 规则4 的旧前缀换算只作用于存在性判断，不参与链指纹计算；换算表写在校验器顶部并注明只服务历史条目，新条目一律写 `qoder-trail/` 真路径，以免它慢慢变成无人负责的永久兼容层
  - receipts/ 仍不预先建空目录：Git 不跟踪空目录，且 README 规定它由第一条 `phase: deploy` 条目带回执时再落，提前建会造出一个没有证据的目录
  - 交付形态按"一个目录可整包取走"决定，而不是继续把工具散在 `scripts/`：大赛要求的是可抽查的使用过程，评审只需要这一个目录加一条 `git log --format` 反查
pr: null
commits: []
receipt: null
```

搬家后的查看路径：`python qoder-trail/qoder_trail_check.py --root .` 看总账，`qoder-trail/TRAIL.md` 读条目，`qoder-trail/sessions/` 比对骨架，`qoder-trail/receipts/` 留部署回执（尚无 deploy 条目）。对大赛要求的实际缺口不在目录，而在两条：全部条目的 `pr`/`commits` 仍是空的，以及部署侧还没有任何 `phase: deploy` 条目与回执。
