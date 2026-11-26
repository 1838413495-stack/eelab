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

搬家后的查看路径：`python qoder-trail/qoder_trail_check.py --root .` 看总账，`qoder-trail/TRAIL.md` 读条目，`qoder-trail/sessions/` 比对骨架，`qoder-trail/receipts/` 留部署回执（尚无 deploy 条目）。对大赛要求的实际缺口不在目录，而在两条：全部条目的 `pr`/`commits` 仍是空的，以及部署侧还没有任何 `phase: deploy` 条目与回执。这两条分别由 T0005 与 T0006 收口。

追加 T0004 之后又跑了一次导出，骨架从 267 条涨到 352 条；涨完之后 T0004 的前 267 条前缀指纹仍然复现 `6a39fb4b…`，这是前缀折叠语义第一次在真数据上被验证，而不只是设计时的推测。

---

## T0005 · 把条目挂到 PR 与 commit 上

```yaml
id: T0005
ts: 2026-11-14T10:29:10Z
line: B
issue: null
refs: [54, T0001, T0002, T0003, T0004]
phase: review
intent: 让 T0001–T0004 有可反查的外部锚点：推送到已开的 PR #54，并把 PR 与 commit 记进条目
session: df3383fb-83f3-4b0e-bdef-b86bbe6237ef
export:
  records: 352
  chain: cd036d86073cd1945e881e43e69d44718193024f030c1913b7ac6dfad5e23408
  prompts: 4
  toolCalls: 110
outputs:
  - qoder-trail/TRAIL.md
  - qoder-trail/README.md
  - qoder-trail/sessions/df3383fb-83f3-4b0e-bdef-b86bbe6237ef.skeleton.jsonl
  - qoder-trail/sessions/df3383fb-83f3-4b0e-bdef-b86bbe6237ef.summary.md
verify:
  - cmd: git show -s --format='%(trailers:key=Qoder-Trail,valueonly=true,only=true)' 29623abd39f48df5b600957f3eac5dd6f701e01e
    result: T0003 与 T0004 两行 trailer，评审从 commit 反查条目不依赖本规范的文字
  - cmd: python qoder-trail/qoder_trail_check.py --root . --since 0ecdba338034c012f2f4902ac3586f7f889c9afc --until 29623abd39f48df5b600957f3eac5dd6f701e01e
    result: 错误 0、告警 0，规则6 对 bd9d11d 与本 commit 的 trailer 全部解析到条目
  - cmd: git merge-base --is-ancestor 29623abd39f48df5b600957f3eac5dd6f701e01e origin/feat/qoder-trail
    result: 退出码 0，条目引用的 commit 确实在远端分支上，不是本地自说自话
  - cmd: python qoder-trail/qoder_trail_check.py --root .
    result: 条目 6，错误 0
judgment:
  - PR 编号与 commit 只写进新条目，不回改 T0001–T0004 的空 `pr`/`commits`：已入账条目一旦被编辑就不再是"当时说了什么"的证据；这条口径同步写进 README 第 4 节，避免下一个人顺手回填
  - 沿用已开的 PR #54 而不是为搬家另开 PR：分支没变、评审上下文还在原处，拆成两条 PR 会让同一件事有两个讨论现场
  - 规则6 只在 `--since`/`--until` 都是完整 40 位 SHA 时才真正执行，传短 SHA 会退化为"跳过 + 告警"。第一次用短 SHA 跑出一屏绿时容易误判成 trailer 校验通过，因此本条目的 verify 一律写完整 SHA
  - PR 正文里的 `scripts/qoder_session_export.py`、`docs/qoder-trail/` 等描述随搬家失效，处理方式是重写正文而不是在条目流里追加一段更正：PR 是活文档，append-only 约束只加在条目流上
pr: 54
commits: [29623ab]
receipt: null
```

与 T0006 共用同一次导出快照（`records: 352`）：两条条目落在同一个 commit，冻结点也只有一个，不必为第二条再导一次。

---

## T0006 · 部署回执口径与"今天没有部署证据"

```yaml
id: T0006
ts: 2026-11-14T10:29:10Z
line: B
issue: 19
refs: [54, T0004]
phase: dev
intent: 定下 receipts/ 的字段与命名口径，并把"部署留痕当前为零"写成事实而不是空缺
session: df3383fb-83f3-4b0e-bdef-b86bbe6237ef
export:
  records: 352
  chain: cd036d86073cd1945e881e43e69d44718193024f030c1913b7ac6dfad5e23408
  prompts: 4
  toolCalls: 110
outputs:
  - qoder-trail/receipts/README.md
  - qoder-trail/README.md
  - qoder-trail/TRAIL.md
verify:
  - cmd: python qoder-trail/qoder_trail_check.py --root .
    result: 条目 6，错误 0，规则5 因无 deploy 条目而不触发
  - cmd: git ls-files qoder-trail/receipts
    result: 只有 qoder-trail/receipts/README.md 一个文件，目录里没有任何伪造回执
  - cmd: python -c "import glob;print(sorted(glob.glob('qoder-trail/receipts/*.json')))"
    result: 空列表，部署条目与回执同时缺席是可核对的事实
judgment:
  - 本账号的 Qoder Sites 在 owned 与 shared 两个 scope 下都是 0 个站点，唯一现成可发的静态页是队友提交的门户 `site/web`；由 B 的账号替他人发布，归属和下架都说不清，因此不拿它凑一条 deploy 留痕
  - 拒绝用"部署规划"冒充"部署证据"：receipts/README.md 明写只收已发生的事实，且 `checks[].expect` 必须写可观察现象（状态码、页面标题、接口字段）而不写"部署成功"
  - 规则5 只能证明回执文件存在，证明不了它是真的。真伪靠 `previewUrl` 当场可访、`operationId` 对回 Qoder、`source.commit` 可解析三条交叉验证——这个能力边界写进 receipts/README.md 末段，不留给评审自己琢磨
  - 部署留痕留到 #19 前端自己可发时真落回执，接受"作品帖里部署部分暂时是空的"这个代价，而不是先造一个看起来完整的目录
pr: 54
commits: []
receipt: null
```

`receipts/README.md` 定的是三件事：回执命名（`sites-*` / `ci-*` / `manual-*`）、必填字段（`siteId` 与 `operationId` 缺一不可，`source.commit` 必须是可解析的完整 SHA）、以及 deploy 条目该带哪两条 verify 命令。等 #19 部署完成，落进来的是真 JSON 回执加一条 `phase: deploy` 条目，而不是把这份口径文档当成证据。

---

## T0007 · #19 前端工程骨架与请求/状态层落地

```yaml
id: T0007
ts: 2026-11-14T11:10:44Z
line: B
issue: 19
refs: [T0003, T0006, 43, 4]
phase: dev
intent: 落地 Vite+React+TS+AntD 工程基座、三端路由守卫、统一请求层与会话/查询缓存状态层，按模块 mock 脱离后端跑通"鉴权+错误"整条链
session: 667d39cb-879b-4ef6-a5c4-2a46d2f556f9
export:
  records: 762
  chain: 4ed9b4452d7e8ecf9faa3eb1d7c00e52a70c494b65c4112c9b23a6782d6e60d4
  prompts: 1
  toolCalls: 231
outputs:
  - frontend/src/api/client.ts
  - frontend/src/api/envelope.ts
  - frontend/src/api/config.ts
  - frontend/src/api/queryClient.ts
  - frontend/src/stores/session.ts
  - frontend/src/router/RequireRole.tsx
  - frontend/src/router/AuthBoundary.tsx
  - frontend/src/router/navigation.ts
  - frontend/src/router/sessionNotice.ts
  - frontend/scripts/check-api-types.mjs
  - frontend/vite.config.ts
  - frontend/README.md
  - frontend/.env.example
  - .github/workflows/frontend.yml
  - qoder-trail/TRAIL.md
  - qoder-trail/sessions/667d39cb-879b-4ef6-a5c4-2a46d2f556f9.skeleton.jsonl
  - qoder-trail/sessions/667d39cb-879b-4ef6-a5c4-2a46d2f556f9.summary.md
verify:
  - cmd: python qoder-trail/qoder_session_export.py --verify qoder-trail/sessions/667d39cb-879b-4ef6-a5c4-2a46d2f556f9.skeleton.jsonl
    result: 记录 762 条、链指纹 4ed9b445…，与本条目 export.chain 一致
  - cmd: python qoder-trail/qoder_trail_check.py --root .
    result: 条目 7，错误 0（T0007 为 dev 条目，规则5 不触发）
  - cmd: grep -n "queryClient.clear()" frontend/src/stores/session.ts
    result: setSession 与 clear 两处命中，跨会话缓存作废钉在 store 一处而非各页面
  - cmd: grep -n "response.status === 401" frontend/src/api/client.ts
    result: 命中失败分支单点，401 清本地会话并通知应用根，请求层不引用路由器
judgment:
  - 解除 T0001/T0003 记录的"本机无 Node"阻塞：取得许可后用 winget 装 Node LTS，非绕过或改用 Docker 兜路径；会话内 PATH 需显式 prepend "/c/Program Files/nodejs" 才取到 node.exe
  - 依赖锁定为可复现组合（React 18.3 / TS 5.9 / Vite 7 / AntD 5.29 / react-router 7 / zustand 5 / TanStack Query 5 / MSW 2），不追注册表最新 major，验收环境因此可重现
  - AI 初版请求层把 401 判定散成"成功后再查 UNAUTHENTICATED_CODES"两支，收敛到失败响应单点并删除死代码与未用常量
  - 浏览器实测暴露跨会话缓存泄漏：登出后以 lin（教师）登录，界面仍渲染上一个学生身份——RequireRole 吃到了缓存里的旧 ["auth","me"]。修复落在 setSession/clear 里 queryClient.clear() 并预置新身份，这条是验收的真实产出而非静态可得的代码
  - 会话失效 reason 被 RequireRole 与 AuthBoundary 两条出口竞态吞掉（实测落到 /login?next= 无 reason，登录页"会话已失效"提示不显示）。改为一次性 sessionNotice 让两条出口拼同一 URL，登录成功即清除，正常登出不误报失效
  - 契约类型漂移脚本首版把 docs/ 相对 frontend/ 解析（路径不存在）且经 npx+shell 触发 DEP0190 弃用告警，改按 package.json 定位真实 CLI、用 process.execPath 直跑，Linux runner 与 Windows 一致且无告警
  - mock 沿用 T0003 的按模块判据而非整包自造：auth/users/files/reports/ai-reviews 打 main 已有端点，teaching/experiments/reviews/grades 才 mock；ServiceStrip 与登录页明示被 mock 的模块，评审不会把假数据当已交付功能
  - 登录页与三端首页为最小占位（视觉归 #44→#20/#33/#41），未实现菜单以禁用态标注归属 issue，不造空页面；单包 >500kB 警告刻意不处理——真实路由树前分包只增噪声
  - 组件级测试未引入 @testing-library：当前只有请求层有可测行为，7 例覆盖头注入/409/401/429/非信封/204/参数过滤，界面测试等 #20 出真实页面再加，不在骨架里铺空壳
pr: null
commits: []
receipt: null
```

本条目是 dev 阶段，`pr`/`commits` 按 §4 只记落地那一刻已存在的锚点：#19 代码与留痕条目同处新建分支 `feat/role-b-frontend`（基于 `feat/qoder-trail`，使条目链 T0006→T0007 连续），尚未推送、未开 PR，故 `pr: null`；本 commit 自身 SHA 不写进自己的 `commits`（自引用悖论，与 T0001–T0004 同口径）。推送与 PR 就绪时由后续条目补 `pr` 与此前 commit 短 SHA。

T0006 明确把部署留痕推到"#19 前端自己可发时真落回执"，本条目只交付可构建的前端工程与请求链，未触发部署，因此仍无 `phase: deploy` 条目与 `receipts/` 回执——这是事实而非遗漏，部署侧证据留待真发布后补。

---

## T0008 · #32 异步任务进度接入

```yaml
id: T0008
ts: 2026-11-14T12:21:00Z
line: B
issue: 32
refs: [T0007, 43]
phase: dev
intent: 接入异步评阅任务进度——SSE-over-fetch 订阅、断线重连与轮询兜底、resume 重放，落管理员端 /admin/progress 进度页与 ai-reviews mock 流
session: 667d39cb-879b-4ef6-a5c4-2a46d2f556f9
export:
  records: 1205
  chain: ee8e384fbee91854cfd6df1e59a67763eb1fb7217759eef8f5491d4a1756fbea
  prompts: 3
  toolCalls: 349
outputs:
  - frontend/src/api/sse.ts
  - frontend/src/api/sse.test.ts
  - frontend/src/api/modules/aiReviews.ts
  - frontend/src/api/client.ts
  - frontend/src/hooks/useReviewJobProgress.ts
  - frontend/src/pages/ReviewJobProgress.tsx
  - frontend/src/router/index.tsx
  - frontend/src/layouts/RoleLayout.tsx
  - frontend/src/mocks/handlers/aiReviews.ts
  - frontend/src/mocks/handlers/index.ts
  - qoder-trail/TRAIL.md
  - qoder-trail/sessions/667d39cb-879b-4ef6-a5c4-2a46d2f556f9.skeleton.jsonl
  - qoder-trail/sessions/667d39cb-879b-4ef6-a5c4-2a46d2f556f9.summary.md
verify:
  - cmd: python qoder-trail/qoder_session_export.py --verify qoder-trail/sessions/667d39cb-879b-4ef6-a5c4-2a46d2f556f9.skeleton.jsonl
    result: 记录 1205 条、链指纹 ee8e384f…，与本条目 export.chain 一致（同会话较 T0007 前缀折叠后增长）
  - cmd: python qoder-trail/qoder_trail_check.py --root .
    result: 条目 8，错误 0（T0008 为 dev 条目，规则5 不触发）
  - cmd: grep -n "response.body.getReader()" frontend/src/api/sse.ts
    result: 命中 fetch 响应体的流式读取器，证明走 SSE-over-fetch 而非 EventSource（EventSource 不能带 §9 要求的 Bearer 头）
  - cmd: grep -n "onClose: scheduleReconnect" frontend/src/hooks/useReviewJobProgress.ts
    result: 非终局收线接回重连调度，重连与 startPolling 降级同挂一个 cancelled/terminal 闩
judgment:
  - 传输选型定死在 SSE-over-fetch：契约 §9 要求事件流带 Authorization: Bearer，而浏览器 EventSource 不能设请求头，故手搓 splitSseFrames/parseSseFrame；两者拆成纯函数以便脱浏览器单测（10 例：注释心跳帧不发事件、多行 data 以换行拼接、冒号后单个前导空格属分隔符须剥、未闭合尾段留在 rest 不提前当完整帧）
  - 停流只认事件名不猜 body：done/failed 即停订阅并停轮询，progress 复位重连退避——与"服务端发完终局帧主动收线"对齐，避免解析 data 猜状态与收线竞态
  - 重连降级定则：指数退避 1s 起、封顶 15s、最多 5 次，超阈值降级 3s GET /jobs/{id} 快照轮询；快照与 SSE 首帧都携带当前状态，故首屏与断线补齐都不丢数、不重复计数
  - resume 语义收敛为"只重启订阅"：POST /jobs/{id}/resume 后 bump nonce 让 effect 重开流，ResumeReviewJobOut 的重放/跳过已成功/进行中/预算耗尽四项单列展示，409 AI_JOB_NOT_RESUMABLE 归入 error 提示不抛崩页面
  - 浏览器实测（ai-reviews mock 首连在 50% 主动断流以制造重连）：网络层见 3 次 GET /jobs/9001/events，进度实时爬到 COMPLETED 且 finished_at 落值，点"恢复/重放无人认领的行"返回 200 并重订阅——重连与失败重试是被观测到的行为而非静态代码
  - 修 typecheck/lint 两处：hook 闭包内 jobId 在 fetchReviewJob/openReviewJobEvents 的嵌套函数里丢失 number 收窄（TS2345），守卫后 `const id = jobId` 捕获再传；null 复位从 effect 顶层直接 setState 改为 hoisted resetIdle() 调用，避开 react-hooks/set-state-in-effect 级联渲染告警而不减语义
  - 承接用户"先实现功能界面、后续再优化"：进度页只做功能完整的最小 UI，视觉打磨与分包不在本条；>500kB chunk 警告仍刻意不处理（同 T0007 口径）
  - 按模块 mock 不变：ai-reviews 打 main 已有端点故默认仍走真接口，本地 .env.development.local（gitignored、未提交）临时把 auth+ai-reviews 交给 MSW 仅为脱离后端跑演示，ServiceStrip 明示被 mock 模块，评审不会把假流当已交付真网关
pr: null
commits: []
receipt: null
```

本条目仍是 dev 阶段，`pr`/`commits` 按 §4 只记落地时已存在的锚点：#32 代码与留痕条目同处分支 `feat/role-b-frontend`（承接 T0007，条目链 T0007→T0008 连续），尚未推送、未开 PR，故 `pr: null`；本 commit 自身 SHA 不写进自己的 `commits`（自引用悖论，与 T0001–T0007 同口径）。因与 T0007 是同一会话，导出记录按前缀折叠增长（762→1205），故本条目 `records`/`chain`/`prompts`/`toolCalls` 取导出时刻的更大值，不回改 T0007 已入账的数字。

未触发部署，故无 `phase: deploy` 条目与 `receipts/` 回执；后端 ai-reviews 网关尚未联调，进度链的真实数据来源仍是 mock，真实订阅证据留待后端可用后再落条目。

---

## T0009 · #22 编辑器契约层先行（reports API 模块 + 学生侧状态机接线）

```yaml
id: T0009
ts: 2026-11-14T13:41:00Z
line: B
issue: 22
refs: [T0008, 43, 9]
phase: dev
intent: 不等 #34 视觉设计，先落 #22 中与信息架构无关的契约底座——合 main 取 #9 已落地的 reports 契约、刷新 OpenAPI 类型、写 reports 网络模块与学生侧状态机合法性接线并单测
session: 667d39cb-879b-4ef6-a5c4-2a46d2f556f9
export:
  records: 1501
  chain: e3d66cd44d198136ca209e133e8804787e7cd7f9bd92383303cf7725208f9981
  prompts: 6
  toolCalls: 422
outputs:
  - frontend/src/api/modules/reports.ts
  - frontend/src/api/modules/reports.test.ts
  - frontend/src/api/types/openapi.d.ts
  - docs/api/openapi.json
  - qoder-trail/TRAIL.md
  - qoder-trail/sessions/667d39cb-879b-4ef6-a5c4-2a46d2f556f9.skeleton.jsonl
  - qoder-trail/sessions/667d39cb-879b-4ef6-a5c4-2a46d2f556f9.summary.md
verify:
  - cmd: python qoder-trail/qoder_session_export.py --verify qoder-trail/sessions/667d39cb-879b-4ef6-a5c4-2a46d2f556f9.skeleton.jsonl
    result: 记录 1501 条、链指纹 e3d66cd4…，与本条目 export.chain 一致（同会话前缀折叠自 T0008 的 1205 增长）
  - cmd: python qoder-trail/qoder_trail_check.py --root .
    result: 条目 9，错误 0（T0009 为 dev 条目，规则5 不触发）
  - cmd: grep -c "\"/api/v1/reports" docs/api/openapi.json
    result: reports 端点成组出现在合入后的 main 快照，坐实 #9 契约已落地、#22 不再需等 #9
  - cmd: grep -n "const EDITABLE" frontend/src/api/modules/reports.ts
    result: 学生侧可编辑集 DRAFT/RETURNED/WITHDRAWN 显式声明，与 api-conventions 第 13.1 节 TRANSITIONS 对齐
judgment:
  - 依 #43 队列核查现实后决定不等 #34：合 origin/main 后 OpenAPI 由 5 端点增至 44，reports 全套（draft/versions/submit/rollback/withdraw）已在 main，#9 前提消失；真正阻塞 #22 的只剩 C 线 #34 的编辑器信息架构，而那不影响契约底座，故按"契约层先行"切开做
  - 合并前先用 merge-tree 预演冲突：本分支只动 frontend/ 与 qoder-trail/，main 只重写 docs/api/openapi.json，交集为空，确认无冲突再合，非盲目 merge
  - 类型快照刷新走既有单点链路：先 check:api 暴露"落后于契约"，再 gen:api 重生成，typecheck 通过证明扩展契约向后兼容 #32 代码；未手改生成物
  - reports 模块严守请求层约定：只经 request() 出入口、按 code 分支不解析 message、写副作用动作（submit）强制 idempotencyKey、正文只约束最外层是对象（第 13.3 节），不替后端猜结构
  - 状态机接线只做学生侧合法子集（edit/submit/withdraw 三个集合），权威仍在后端 409 REPORT_STATE_INVALID；前端据此在进入只读态禁用工具栏，避免把注定失败的动作发上网络——这是契约层的纯逻辑，不需要 #34 视觉决策即可测
  - 未铺 Tiptap UI、未接 reports 到任何页面：#22 本体与编辑器视觉归 #34 落地后，本条目只交付被单测锁死的契约底座（8 例覆盖 GET/PATCH/POST 方法路径与幂等头、版本分页透传、8 态可编辑/可提交/可撤回判定），页面等真实设计再加
  - 承接用户"先功能界面后优化"与"正文一律中文"：本会话起新写代码注释与留痕均中文，>500kB 分包警告仍刻意不处理（同 T0007/T0008 口径）
  - mock 判据复核：合入后 experiments 已有真实端点、teaching 仍无，DEFAULT_MOCK_MODULES 未回改（改它属 #26/#21 归属决策，不在契约层动），离线演示用 gitignored 的 .env.development.local 临时把模块交给 MSW，未提交
pr: null
commits: []
receipt: null
```

本条目为 dev 阶段，`pr`/`commits` 按 §4 记落地时已存在的锚点：#22 契约层与条目同处 `feat/role-b-frontend`（承接 T0008，链条 T0008→T0009 连续），未推送、未开 PR，故 `pr: null`；commit 自身 SHA 不写进自己的 `commits`。同会话前缀折叠（1205→1501），取导出时刻更大值，不回改 T0008。

#22 的编辑器视觉本体与内容块（#23/#24）仍待 C 线 #34/#35 落地；本条目交付的是与之解耦、可独立测死的契约底座，作为那条链恢复时的即插前置。未触发部署，无 `phase: deploy` 条目与回执。

## T0010 · #33 设计令牌接入与 React 19 + antd 6.7.0 升级

```yaml
id: T0010
ts: 2026-11-14T23:43:00Z
line: B
issue: 33
refs: [T0009, 43, 33, 22]
phase: dev
intent: 按 docs/design-system.md 第 10 节把 C 线 #33 的 5 个设计交付物接进前端工程；因规范锁定 antd 6.7.0+React 19 与工程现状 antd 5.29+18.3 冲突，经用户拍板"按规范升级"，同步完成 v6 弃用 API 迁移，使控制台零警告的验收项成立
session: 667d39cb-879b-4ef6-a5c4-2a46d2f556f9
export:
  records: 2137
  chain: a6ee1eca2bdad634489daaf85d0a9000e7003882a3fc0e15071f99951512456b
  prompts: 15
  toolCalls: 590
outputs:
  - frontend/src/design/
  - frontend/src/main.tsx
  - frontend/src/theme/antdTheme.ts
  - frontend/src/styles/global.css
  - frontend/src/components/PlaceholderRows.tsx
  - frontend/src/pages/TeacherHome.tsx
  - frontend/src/pages/StudentHome.tsx
  - frontend/src/pages/AdminHome.tsx
  - frontend/src/pages/LoginPage.tsx
  - frontend/src/pages/ReviewJobProgress.tsx
  - frontend/src/components/RequestState.tsx
  - frontend/src/components/ServiceStrip.tsx
  - frontend/src/layouts/RoleLayout.tsx
  - frontend/package.json
  - qoder-trail/TRAIL.md
  - qoder-trail/sessions/667d39cb-879b-4ef6-a5c4-2a46d2f556f9.skeleton.jsonl
  - qoder-trail/sessions/667d39cb-879b-4ef6-a5c4-2a46d2f556f9.summary.md
verify:
  - cmd: python qoder-trail/qoder_session_export.py --verify qoder-trail/sessions/667d39cb-879b-4ef6-a5c4-2a46d2f556f9.skeleton.jsonl
    result: 记录 2137 条、链指纹 a6ee1eca2bdad634…，与本条目 export.chain 一致（同会话前缀折叠自 T0009 的 1501 增长）
  - cmd: python qoder-trail/qoder_trail_check.py --root .
    result: 条目 10，错误 0（规则6 trailer 跳过告警为本地运行常态）
  - cmd: cmp design/antd-theme.ts frontend/src/design/antd-theme.ts
    result: 逐字节一致——升级后 design/ 5 个复制件与 C 源零差异，v5 期间唯一被迫改动（colorBorderDisabled 行）已随版本选择还原
  - cmd: grep -rn "bordered={false}\|direction=\"vertical\"" frontend/src --include=*.tsx
    result: 无输出，v6 弃用 prop 零残留（Tag→variant="filled" 2 处、Space→orientation 3 处、Alert→title 5 处、List→PlaceholderRows 3 页）
  - cmd: python -c "import json;d=json.load(open('frontend/package.json',encoding='utf-8'));print(d['dependencies']['antd'],d['dependencies']['react'])"
    result: ^6.7.0 ^19.3.1，与 design/package.json 锁定版本对齐
judgment:
  - 版本冲突先量边界再决策：C 规范 10.1 锁定 antd 6.7.0+React 19，工程实际 5.29+18.3。先在 v5 上真实接入验证，唯一不兼容点是 v6 才有的 colorBorderDisabled 别名令牌（TS 直接报错），据此把"留 v5 记偏差"与"按规范升级"两条路的代价摆给用户；用户选升级后该差异自动消失
  - 弃用 API 靠浏览器实测抓而非迁移文档背：C 的 10.6 验收只列了 Alert/Space 两处，教师端页面实测控制台另暴露 Tag bordered 与 List 整体弃用两条警告；以实测清单迁移后才复验登录→教师→管理员→评阅进度（SSE 至 COMPLETED）四页链路零警告
  - List 不硬换 Listy：Listy 是虚拟列表（items/rowKey/itemRender，无 header/emptyText），语义不匹配占位页的两行小列表；改以 PlaceholderRows 行结构，分隔线取 var(--eelab-color-neutral-border-subtle) token，遵守规范 10.4"不自造第二套颜色"
  - cssVar 工程选择债随升级消失：antd 6 默认启用 CSS 变量，主题插槽从 eelabTheme+cssVar 覆盖收敛为单行直引，仍保留为 B 线唯一合并点注释指向 C 的单一事实源
  - 样式加载顺序与去重按 10.3 执行：reset→tokens→design/global→业务样式；删除 #19 时期 body background:#f5f5f5——它在顺序上会覆盖 token 背景，是 computed 验证（rgb(84,75,198) 主按钮、--eelab-* 变量）能精确命中的前提
  - draft.ts 判据已过时但不动：teaching/experiments/grades 端点已随 #7/#16/#17 进快照，"main 里还没有端点"的草案注释前提不再成立；类型退役属 #26/#21 归属决策，不在本条目越界（同 T0009 口径）。>500kB chunk 警告刻意不处理（同 T0007/T0008 口径）
  - UI 分工边界确认：#43 队列中 UI 线归 C、前端线归 B——C 交付的是规范+token+原型截图，React/AntD 装配实现归 B；本次接入即该分工第一次闭环，#22 编辑器 UI 的前置（主题与令牌）自此就位
pr: null
commits: []
receipt: null
```

本条目为 dev 阶段，`pr`/`commits` 按 §4 记落地时已存在的锚点：升级与接入改动同在 `feat/role-b-frontend`（承接 T0009，链条 T0009→T0010 连续），未推送、未开 PR，故 `pr: null`；commit 自身 SHA 不写进自己的 `commits`。同会话前缀折叠（1501→2137），取导出时刻更大值，不回改 T0009 已入账的数字。

antd 6 的升级决策同时解锁 #22 编辑器 UI：主题与令牌已就位，Tiptap 本体可对照 #34 IA 文档与截图直接开工。未触发部署，无 `phase: deploy` 条目与回执。

## T0011 · #22 七类内容块、四态与草稿保存闭环

```yaml
id: T0011
ts: 2026-11-15T09:04:02Z
line: B
issue: 22
refs: [34, 35, 21, 33]
phase: dev
intent: 交付 #22 编辑器本体与自动保存：七类内容块、四态、插入菜单与上传先接成可用编辑面；核对「自动存成草稿」文案时发现保存请求并不存在，补齐 2 秒防抖保存、失败提示、离页未保存拦截与刷新恢复，并在报告页补版本回滚，替换不实文案
session: a759fb06-b2f4-47fd-9ac2-b58cc005a970
export:
  records: 4376
  chain: 862b57ef88999b4f11ed4f701c1ebe1d9ab794d94ae4ec6b33a96ccb12b392f1
  prompts: 22
  toolCalls: 1357
outputs:
  - frontend/src/features/editor/schema.ts
  - frontend/src/features/editor/extensions.ts
  - frontend/src/features/editor/commands.ts
  - frontend/src/features/editor/serialize.ts
  - frontend/src/features/editor/blockState.ts
  - frontend/src/features/editor/nodeViews/BlockView.tsx
  - frontend/src/features/editor/nodeViews/SectionView.tsx
  - frontend/src/features/editor/nodeViews/index.ts
  - frontend/src/features/editor/editor.css
  - frontend/src/features/editor/views.test.tsx
  - frontend/src/pages/StudentReportEditorPage.tsx
  - frontend/src/pages/StudentReportEditorPage.test.tsx
  - frontend/src/hooks/useDraftAutosave.ts
  - frontend/src/hooks/useDraftAutosave.test.tsx
  - frontend/src/api/client.ts
  - frontend/src/api/modules/reports.ts
  - frontend/src/pages/StudentReportPage.tsx
  - frontend/src/pages/StudentReportPage.test.tsx
  - frontend/README.md
  - docs/competition/screenshots/issue-22/01-editor-autosave.png
  - docs/competition/screenshots/issue-22/02-editor-restored-buffer.png
  - docs/competition/screenshots/issue-22/03-rollback-confirm.png
  - docs/competition/screenshots/issue-22/04-rollback-version-created.png
  - qoder-trail/TRAIL.md
verify:
  - cmd: cd frontend && npm run lint
    result: eslint 无 error 无 warning
  - cmd: cd frontend && npm run typecheck
    result: tsc --noEmit 通过，无输出
  - cmd: cd frontend && npm run test
    result: 17 个测试文件、151 例全部通过；含 useDraftAutosave 9 例、报告编辑页 8 例、报告页回滚 2 例、七类块视图 12 例
  - cmd: cd frontend && npm run build
    result: built in 6.84s；仅保留既有 >500 kB 分包警告
  - cmd: cd frontend && npm run check:api
    result: 类型快照与契约一致
  - cmd: python qoder-trail/qoder_session_export.py --verify qoder-trail/sessions/a759fb06-b2f4-47fd-9ac2-b58cc005a970.skeleton.jsonl
    result: 记录 4376 条，链指纹 862b57ef…，与 export.chain 一致
judgment:
  - 先证伪再补实现：页面写着「自动存成草稿」，但全仓没有 saveReportDraft 的调用点，因此不把文案当已完成；先按「未保存」实现并改掉文案，而不是留着假承诺
  - 防抖取契约 13.3 的 2 秒与 300 秒合并窗口；429 读 Retry-After 退避并封顶 30 秒，不自行发起重试风暴
  - 1 MiB 上限在发请求前预检，超限不发网络请求、只留本地缓冲（沿用上传预检的同一条口径）
  - 离页保护分四层：sessionStorage 暂存、beforeunload 仅在脏时拦截、pagehide 带 keepalive 补发、SPA 卸载走普通请求；恢复后横幅明说「还没存进草稿」，不把缓存当已保存
  - 回滚按契约为「复制成新版本」，不删历史；最新版不出现回滚入口，避免无意义操作
  - 与契约的差异不静默：表格单元格换行拼纯文本、语言/名称走纯文本前缀、SVG/CSV 白名单待统一、自由块使用 free 键，全部写进 README 的已知差异
  - 浏览器对真实 mock 链路复验：三次 PATCH 草稿成功、指示器状态迁移、刷新后恢复横幅、回滚生成新版本且历史保留；控制台仅有 Vite/React DevTools 提示，截图 4 张入档
  - 未提交、未推送：遵循「前端全部做完再统一推送」的用户边界，pr/commits 留空，等待另行指令
pr: null
commits: []
receipt: null
```

本条目为 dev 阶段，工作发生在 `feat/role-b-frontend` 工作树 `D:\VS Code项目\eelab-frontend`；按 §4 只记已存在的锚点，尚无 commit/PR，故 `pr: null`、`commits: []`。会话 `a759fb06` 自 #22 切片②起连续记录，上一份契约层条目为 T0009（同在 `feat/role-b-frontend`），链条 T0009→T0011 连续；T0010 是插入的 #33 升级，不回改。

上传功能的 SVG/CSV 白名单口径仍未与后端统一，正式验收上传前需另开条目收口。未触发部署，无 `phase: deploy` 条目与回执。

## T0012 · #22 交接包比对与上传白名单口径收口

```yaml
id: T0012
ts: 2026-11-15T10:05:26Z
line: B
issue: 22
refs: [T0011, 34, 35, 19]
phase: dev
intent: 收口 T0011 遗留的三类风险项：把交接包与仓库 design/、docs/、frontend/src/design/ 逐项比对确认无遗漏规范；按用户"后端冻结、前后端分离"的裁决把 SVG/CSV 白名单争议定为后端 CATEGORY_POLICY 唯一事实源并写入勘误；同时修掉上传预检误拒 xlsx/docx/pptx 的真实缺陷
session: a759fb06-b2f4-47fd-9ac2-b58cc005a970
export:
  records: 4803
  chain: 2e4a60a87ea490bda6f702433328b2be78b0f257dcaea31ed2df42f969425f95
  prompts: 26
  toolCalls: 1492
outputs:
  - docs/content-blocks.md
  - frontend/README.md
  - frontend/src/api/modules/files.ts
  - frontend/src/mocks/editorContract.test.ts
  - qoder-trail/TRAIL.md
  - qoder-trail/sessions/a759fb06-b2f4-47fd-9ac2-b58cc005a970.skeleton.jsonl
  - qoder-trail/sessions/a759fb06-b2f4-47fd-9ac2-b58cc005a970.summary.md
verify:
  - cmd: diff -r（交接包 handover/ 20 个文件 vs 仓库 design/、docs/、frontend/src/design/）
    result: 除 CRLF 行尾外逐字节一致；仅 docs/handover-frontend-ui.md 与 index.html 为包内新增且已消费，包 README 差异与本项目无关；无遗失规范
  - cmd: cd frontend && npm run lint && npm run typecheck
    result: eslint 无 error 无 warning；tsc --noEmit 无输出
  - cmd: cd frontend && npx vitest run editorContract
    result: 13 例通过，含新增「浏览器给不出 MIME 时按扩展名补标准类型」与「CSV 不在附件白名单」两例
  - cmd: cd frontend && npm run test
    result: 17 个测试文件、153 例全部通过（较 T0011 的 151 增加 2 例）
  - cmd: cd frontend && npm run build && npm run check:api
    result: built in 6.80s，仅既有 >500 kB 分包警告；类型快照与契约一致
  - cmd: python qoder-trail/qoder_session_export.py --verify qoder-trail/sessions/a759fb06-b2f4-47fd-9ac2-b58cc005a970.skeleton.jsonl
    result: 记录 4803 条，链指纹 2e4a60a8…，与 export.chain 一致（同会话前缀折叠自 T0011 的 4376 增长）
  - cmd: 浏览器对 mock 链路复验上传（browser-use 注入 File + 读网络日志）
    result: PNG 走 POST /files/uploads 201 → PUT /files/uploads/9100 200 → GET /files/9100/preview-url 200，且触发 PATCH /reports/301/draft 200；CSV 与 SVG 被本地预检拦下、文案列出真实白名单，网络日志中无任何上传请求；控制台仅 Vite/React DevTools 提示
judgment:
  - 交接包先做全量比对再决定吸收什么：20 个文件与仓库现有 design/、docs/ 逐字节对照，结论是包内没有仓库缺的规范（design/docs 全部一致、仅行尾差异），因此不复制、不用静态原型替换 React 页面，结论比"逐个看一遍"更可复核
  - 白名单争议按用户裁决收口而非改后端：后端冻结、两端分离，报告块上传以 files/service.py 的 CATEGORY_POLICY 为唯一事实源；docs/content-blocks.md 以引用块追加实现勘误（SVG 导 PNG、CSV 转 XLSX 或 ZIP），规范正文不动——勘误与规范分离，读者能看出哪句是设计意图、哪句是实现约束
  - 顺手修掉一个真实缺陷：原预检用去掉括号说明后的扩展名匹配，浏览器不给 MIME 时 .xlsx/.docx 会被误拒；改为显式 extensions 数组 + MIME_BY_EXTENSION 推断标准类型后再发上传，并补两例契约测试锁住该行为，属于"发现即修"而不是留待验收
  - README 与实现对齐而非继续美化文案：七类块不含自由块（free 只是可删标记）、四态为 空/编辑/错误/预览、字段按 formula.src / code.lang / table.rows 结构化、纯文本按 #11 实测逐格换行——上一轮 README 里写错的措辞逐条改正
  - 分包仍不提前做：主包 gzip 约 504 kB 的警告与 #23 的 KaTeX/CodeMirror 一起处理（用户已选"#23 之后统一做"），避免两次调整构建
  - 未提交、未推送：遵循"前端全部做完再统一推送"的用户边界；pr/commits 留空
pr: null
commits: []
receipt: null
```

本条目为 dev 阶段，工作仍发生在 `feat/role-b-frontend` 工作树 `D:\VS Code项目\eelab-frontend`；按 §4 只记已存在的锚点，尚无 commit/PR，故 `pr: null`、`commits: []`。同会话前缀折叠（4376→4803），取导出时刻更大值，不回改 T0011。

上传白名单的"产品文档写 SVG/CSV、后端不收"这一冲突至此关闭为文档勘误；若后续后端放开，只需删勘误与扩展 `REPORT_UPLOAD_POLICY`，代码侧无其他耦合。未触发部署，无 `phase: deploy` 条目与回执。

## T0013 · P0/P1/P2 验收关闭与 UX 收口批次

```yaml
id: T0013
ts: 2026-11-23T15:35:11Z
line: B
issue: 46
refs: [T0012, 23, 47, 25, 30, 31, 32, 33]
phase: dev
intent: 关闭验收清单并交付 UX 收口批次：P0 三角色真栈闭环复验（mock 全关、4xx/异常路径修复）；P1 依赖审计清零、首屏传输 643→303 kB、无障碍 0 违规、关键页面视觉基线；P2 README 时效重写与备份恢复演练脚本化（drill.sh 真跑一轮 DRILL PASS）；UX 收口删登录页死交互、mock 默认置空、成绩分析页接 #30 真端点并修导出状态大小写 bug、学生成绩入口按 /grades/me 交付、批阅未保存守卫与行级校验、状态与口径三页修复
session: c62cfceb-3d7d-453b-9d17-d3fb67b5fcc4
export:
  records: 2467
  chain: 871c532c6dfb927096698cb814b0d7c33f64fca0b81f5b8ae7542f4672e11d8c
  prompts: 12
  toolCalls: 683
outputs:
  - frontend/e2e/visual.spec.ts
  - frontend/e2e/a11y.spec.ts
  - frontend/e2e/helpers.ts
  - frontend/playwright.config.ts
  - frontend/.gitignore
  - frontend/src/api/config.ts
  - frontend/src/api/modules/grades.ts
  - frontend/src/mocks/handlers/grades.ts
  - frontend/src/pages/LoginPage.tsx
  - frontend/src/pages/LoginPage.test.tsx
  - frontend/src/pages/StudentGradesListPage.tsx
  - frontend/src/pages/StudentGradePage.tsx
  - frontend/src/pages/StudentReportPage.tsx
  - frontend/src/pages/TeacherAnalyticsPage.tsx
  - frontend/src/pages/TeacherHome.tsx
  - frontend/src/pages/TeacherReviewDetailPage.tsx
  - frontend/src/pages/TeacherTasksPage.tsx
  - frontend/src/pages/AdminHome.tsx
  - frontend/src/pages/ReviewJobProgress.tsx
  - frontend/src/pages/admin/UsersPanel.tsx
  - frontend/src/layouts/RoleLayout.tsx
  - frontend/src/router/index.tsx
  - frontend/src/router/navigation.ts
  - frontend/src/features/datetime.test.ts
  - frontend/vite.config.ts
  - deploy/scripts/drill.sh
  - deploy/scripts/backup.sh
  - deploy/scripts/restore.sh
  - deploy/README.md
  - README.md
  - backend/README.md
  - qoder-trail/TRAIL.md
  - qoder-trail/sessions/c62cfceb-3d7d-453b-9d17-d3fb67b5fcc4.skeleton.jsonl
  - qoder-trail/sessions/c62cfceb-3d7d-453b-9d17-d3fb67b5fcc4.summary.md
verify:
  - cmd: python qoder-trail/qoder_session_export.py --verify qoder-trail/sessions/c62cfceb-3d7d-453b-9d17-d3fb67b5fcc4.skeleton.jsonl
    result: 记录 2467 条，链指纹 871c532c6dfb9270…，与本条目 export.chain 一致
  - cmd: cd frontend && npm run test
    result: 35 个测试文件、298 例全部通过
  - cmd: cd frontend && npm run lint && npm run typecheck
    result: eslint 无输出，tsc --noEmit 无输出
  - cmd: cd frontend && npm audit
    result: found 0 vulnerabilities（P1 #5，未用 --force，靠升级/替换依赖达成）
  - cmd: cd frontend && npm run build
    result: 构建通过；登录首屏实际传输约 303 kB（此前 643 kB），chunkSizeWarningLimit 保持 600 未抬
  - cmd: cd frontend && npx playwright test
    result: 13/13 通过（axe 无障碍 0 违规 + 视觉基线含重拍后的登录页）
  - cmd: bash deploy/scripts/drill.sh
    result: DRILL PASS（备份→恢复→健康检查→S3 探针全链路，需本地 compose 栈在跑）
judgment:
  - 手机验证码登录查证后删除而非保留：追溯到它是早期门户移植带来的纯 UI 装饰（无端点、无后端计划），按"死交互不留"的既定口径删掉 tab 行与记住密码/忘记密码，并补测试锁住"不再出现"；凭据提示改为指向部署说明
  - mock 从默认接管改为显式 opt-in：DEFAULT_MOCK_MODULES 置空让 dev 默认连真栈，MSW 能力保留给离线场景——直接删 mock 会杀掉离线开发，保留默认接管则继续制造"看起来通了其实被拦"的误判
  - 成绩分析页从"诚实降级"升级为接真端点：原计划只把硬编码演示改成诚实空态，复查发现 #30 后端 summary/distribution/common-issues 三端点已上线，改为全量真数接入，并顺带修掉导出状态小写比较永不命中的 bug（后端枚举是大写）
  - 学生成绩入口不等 #25：后端没有按实验取成绩的端点，改用 /grades/me + 前端过滤交付，保持交付节奏；#25 端点改造另立条目收口
  - 复验中揪出比例口径误读：总览把后端的归一化比例（0.7263）当"平均分"裸显，按 definitions 口径改为"平均得分率 72.63%"——这是浏览器复验发现的显示缺陷，不是提前臆测
  - P0 期 15 个一次性调试脚本经用户确认后删除：正式演练已脚本化为 drill.sh，临时脚本互引 exec 且含硬编码演示口令，从未入库，删除无锚点损失
pr: null
commits: []
receipt: null
```

本条目为 dev 阶段，按 §4 只记落地一刻已存在的锚点，PR 编号由后续条目补链。会话 `c62cfceb` 自 P0 真栈验收起连续记录，含 P1/P2 与 UX 收口全批次。

遗留两件：#25 的按实验成绩端点、#72 的 AI 供应商接入，均经用户确认延后，不在本批次越界。未触发部署，无 `phase: deploy` 条目与回执。

---

## T0014 · 青绿主题收口与遗留隐患修复批次

```yaml
id: T0014
ts: 2026-11-24T15:38:50Z
line: B
issue: 33
refs: [T0013, 23, 46, 47, 18, 19, 20]
phase: dev
intent: 前端配色收口为锁定的单一青绿并按首页 v1.1 视觉语言重做页面骨架：token 生成器参数化、硬编码色清零、登录页与三端页头（A 段）落地；随后修遗留隐患（compose 项目名钉死、dev mock 默认置空并补 teaching actor 过滤、e2e webServer 强制先构建、视觉基线标注 seed 依赖）；修 README 与 design-system 的口径漂移；a11y 页集从 9 扩到 17 并把 axe 违规清零；入口块 603.85→541.57 kB（三端外壳懒加载，阈值未抬）
session: faabbc98-7512-4c5d-830a-f650694b3180
export:
  records: 4997
  chain: 405252178fb57b22d8b48ccda490ff90e2673fed52a990a89a7bf9e3da37aba2
  prompts: 23
  toolCalls: 1492
outputs:
  - design/tokens.json
  - design/tokens.css
  - design/tokens.ts
  - design/antd-theme.ts
  - design/scripts/build-tokens-css.mjs
  - design/scripts/check-contrast.mjs
  - frontend/src/design/tokens.json
  - frontend/src/design/tokens.css
  - frontend/src/design/tokens.ts
  - frontend/src/design/antd-theme.ts
  - frontend/src/design/palette.test.ts
  - frontend/src/theme/antdTheme.ts
  - frontend/src/components/PageHeader.tsx
  - frontend/src/components/page-header.css
  - frontend/src/components/TaskFieldReviewCard.tsx
  - frontend/src/layouts/RoleLayout.tsx
  - frontend/src/layouts/rolelayout.css
  - frontend/src/pages/LoginPage.tsx
  - frontend/src/pages/login.css
  - frontend/src/pages/StudentHome.tsx
  - frontend/src/pages/StudentExperimentRequirements.tsx
  - frontend/src/pages/StudentReportPage.tsx
  - frontend/src/pages/StudentReportEditorPage.tsx
  - frontend/src/pages/StudentGradesListPage.tsx
  - frontend/src/pages/StudentGradePage.tsx
  - frontend/src/pages/TeacherHome.tsx
  - frontend/src/pages/TeacherTasksPage.tsx
  - frontend/src/pages/TeacherTaskDetailPage.tsx
  - frontend/src/pages/TeacherSubmissionsPage.tsx
  - frontend/src/pages/TeacherReviewDetailPage.tsx
  - frontend/src/pages/TeacherRubricsPage.tsx
  - frontend/src/pages/TeacherRubricDetailPage.tsx
  - frontend/src/pages/TeacherAnalyticsPage.tsx
  - frontend/src/pages/ReviewJobProgress.tsx
  - frontend/src/pages/AdminHome.tsx
  - frontend/src/features/aiState.ts
  - frontend/src/features/aiState.test.ts
  - frontend/src/features/editor/editor.css
  - frontend/src/features/evidence/BlockViews.tsx
  - frontend/src/features/evidence/PdfPreview.tsx
  - frontend/src/features/evidence/evidence.css
  - frontend/src/mocks/handlers/teaching.ts
  - frontend/src/mocks/handlers/taskDrafts.ts
  - frontend/src/mocks/teachingContract.test.ts
  - frontend/src/router/RequireRole.tsx
  - frontend/src/router/index.tsx
  - frontend/e2e/a11y.spec.ts
  - frontend/e2e/visual.spec.ts
  - frontend/e2e/visual.spec.ts-snapshots/login-win32.png
  - frontend/e2e/visual.spec.ts-snapshots/student-home-win32.png
  - frontend/e2e/visual.spec.ts-snapshots/teacher-home-win32.png
  - frontend/e2e/visual.spec.ts-snapshots/teacher-tasks-win32.png
  - frontend/e2e/visual.spec.ts-snapshots/teacher-task-detail-win32.png
  - frontend/e2e/visual.spec.ts-snapshots/teacher-review-detail-win32.png
  - frontend/e2e/visual.spec.ts-snapshots/admin-home-win32.png
  - frontend/playwright.config.ts
  - frontend/.env.example
  - frontend/index.html
  - frontend/public/brand/logo-mark-96.png
  - frontend/public/brand/mascot-analytics.png
  - frontend/README.md
  - deploy/docker-compose.yml
  - deploy/README.md
  - docs/design-system.md
  - docs/student-editor-ia.md
  - docs/task-console.md
  - README.md
  - qoder-trail/qoder_session_export.py
  - qoder-trail/README.md
  - qoder-trail/TRAIL.md
  - qoder-trail/sessions/faabbc98-7512-4c5d-830a-f650694b3180.skeleton.jsonl
  - qoder-trail/sessions/faabbc98-7512-4c5d-830a-f650694b3180.summary.md
verify:
  - cmd: python qoder-trail/qoder_session_export.py --verify qoder-trail/sessions/faabbc98-7512-4c5d-830a-f650694b3180.skeleton.jsonl
    result: 记录 4997 条，链指纹 405252178fb57b22…，与本条目 export.chain 一致
  - cmd: python qoder-trail/qoder_trail_check.py --root .
    result: 条目 14，错误 0
  - cmd: cd frontend && npx tsc --noEmit && npx eslint .
    result: 两条均无输出
  - cmd: cd frontend && npm run test
    result: 37 个测试文件、307 例全部通过（含新增 palette.test.ts 锁单一色板、teachingContract.test.ts 锁 mock↔契约）
  - cmd: cd frontend && npx playwright test
    result: 24/24 通过（17 页 axe 违规均为 []，7 张 win32 视觉基线按真栈 seed 重出）
  - cmd: node design/scripts/check-contrast.mjs
    result: 阈值内全部达标；主色在 primarySoft 上 4.39:1、在警示底上 4.498:1 记为已知不足，浅色底文字一律取对应 softText
  - cmd: cd frontend && npm run build
    result: 入口块 541.57 kB raw / 182.25 kB gzip，低于保持未抬的 chunkSizeWarningLimit 600，构建零超大块警告
  - cmd: 浏览器侧量首屏（vite preview + Playwright 响应体累计，含响应头）
    result: 登录首屏传输 299.91 kB、其中 JS 294.54 kB；品牌图片 92.19 kB 另计
  - cmd: 对导出骨架递归扫描仓库外项目名、隐藏前缀、家目录与主机名形态（清单见 qoder-trail/README.md §7，名字本身不落仓库）
    result: 零命中；69 处路径字段落为 [REDACTED:external]，host 落为 host-<sha256前12位>
judgment:
  - 参考对象只取配色数值，代码一律在本会话由 Qoder 重写——用户口径明确"不能直接照搬"且两个项目互不相属；因此仓库内（含注释、文档、导出件）不出现该名字，导出器的名字清单放在仓库之外，否则脱敏规则本身成了被脱敏对象的广告
  - 老版 indigo 主题与 VITE_THEME 开关删除而非留 flag：用户定"老版的不要了"，双主题长期分叉会让 token 三处副本（design/、frontend/src/design/、theme/）失去单一真相
  - 入口块 603.85 kB 超阈值不靠抬 `chunkSizeWarningLimit`、也不恢复 antd 手工分包解决：查因是 /login 经 RequireRole 静态拖入三端外壳，改为外壳懒加载后降到 541.57 kB，阈值保持 600 且警告自然消失
  - a11y 扩面后 AI 把 8 项违规列成待办清单，人判为扩页集的前提是清零，逐条修（展开列空表头补 columnTitle、警示浅底链接色改 softText）后才把 17 页定为正式验收面
  - design-system §13 原写"页面级 spec 已建、视觉回归由 CI 兜住"与实况不符：CI 只跑 lint/typecheck/test/build/check:api。按实测改为"基线是 win32 本地产物、依赖 seed、CI 不跑 Playwright"——文档不得声称未执行的门禁
  - 导出前递归核查明文字段，发现明文路径会带出外部项目目录与 Temp 家目录，故先给导出器补结构性脱敏（上溯/家目录/仓库外绝对路径）并重测误伤（仓库内路径必须原样保留）再正式导出；本条目 chain 指纹是在脱敏后骨架上计算的
  - 执行顺序按用户指定拆成 A+B+D 先行、C（入口瘦身）后置，避免瘦身改动和主题改动混在同一次回归里定位不清
pr: null
commits: []
receipt: null
```

本批次未触发部署，无 `phase: deploy` 条目与回执；PR 编号由后续条目按 §4 补链。

两件仍开：#72 真实 AI 供应商联调（开发态继续用 seed 的 AI 结果走通教师侧），个人档案页自服务改造需后端单独批准，本批次只讨论未动代码。

## T0015 · 产品首页进应用与成绩分析入口修复

```yaml
id: T0015
ts: 2026-11-24T17:37:57Z
line: B
issue: 33
refs: [T0014, 23, 46, 47, 30]
phase: dev
intent: 把锁定的产品首页移植进正式前端：`/` 恒定渲染首页（首页优先，已登录只把入口文案换成「进入工作台」），首页 129 个局部变量并入 --eelab-*（tokens.json 1.4.0），界面复刻按 960×600 设计面等比缩放且放大封顶 1×；a11y 页集 17→19、视觉基线 7→8（新增 landing-home）；修侧栏「成绩与分析」无参地址落到 404（补实验选择路由 + 菜单 key↔路由同源的回归测试）；README 与 design-system 口径按 2026-11-25 实测同步
session: faabbc98-7512-4c5d-830a-f650694b3180
export:
  records: 6452
  chain: 3c2b8b5043ef142f7cc4504ac63f3385e829e26bdb18c8588c4ae70ad344d0e8
  prompts: 29
  toolCalls: 1922
outputs:
  - frontend/src/pages/LandingPage.tsx
  - frontend/src/pages/landing.css
  - frontend/src/pages/landingMocks.ts
  - frontend/src/router/index.tsx
  - frontend/src/router/navigation.test.ts
  - frontend/src/pages/TeacherAnalyticsPage.tsx
  - frontend/src/design/tokens.json
  - frontend/src/design/tokens.css
  - design/tokens.json
  - design/tokens.css
  - frontend/e2e/a11y.spec.ts
  - frontend/e2e/visual.spec.ts
  - frontend/e2e/visual.spec.ts-snapshots/landing-home-win32.png
  - frontend/public/brand/mascot-chat.png
  - frontend/public/brand/mascot-idle.png
  - frontend/public/brand/mascot-completed.png
  - README.md
  - frontend/README.md
  - docs/design-system.md
  - qoder-trail/TRAIL.md
  - qoder-trail/sessions/faabbc98-7512-4c5d-830a-f650694b3180.skeleton.jsonl
  - qoder-trail/sessions/faabbc98-7512-4c5d-830a-f650694b3180.summary.md
verify:
  - cmd: python qoder-trail/qoder_session_export.py --verify qoder-trail/sessions/faabbc98-7512-4c5d-830a-f650694b3180.skeleton.jsonl
    result: 记录 6452 条，链指纹 3c2b8b5043ef142f…，与本条目 export.chain 一致
  - cmd: python qoder-trail/qoder_trail_check.py --root .
    result: 条目 15，错误 0
  - cmd: cd frontend && npx tsc --noEmit && npx eslint .
    result: 两条均无输出
  - cmd: cd frontend && npm run test
    result: 38 个测试文件、317 例全部通过（新增 router/navigation.test.ts 钉菜单 key 必有路由）
  - cmd: cd frontend && npx playwright test
    result: 27/27 通过（19 页 axe 违规均为 []，含 `/` 与成绩分析入口；8 张 win32 视觉基线）
  - cmd: node design/scripts/build-tokens-css.mjs --check
    result: tokens.css 与 tokens.json 一致（首页段并入后仍单一真相）
  - cmd: node design/scripts/check-contrast.mjs
    result: 阈值内全部达标
  - cmd: cd frontend && npm run build
    result: 入口块 541.64 kB raw / 182.26 kB gzip，低于保持未抬的 chunkSizeWarningLimit 600，构建零超大块警告
  - cmd: 浏览器侧量首屏（vite preview + Playwright 响应体累计，含响应头）
    result: /login 299.58 kB、产品首页 / 313.71 kB（差额是首页块 JS 8.85 + CSS 5.27）；品牌图 92.27 kB 另计
  - cmd: 真后端 eelab-p0 栈 + 官方种子走通登录与分析动线（Playwright，控制台零 error）
    result: / → 登录体验 → /login → 提交落 /teacher；侧栏点「成绩与分析」落 /teacher/analytics 出实验选择器，选 #1 进 /teacher/analytics/1 且五张统计卡齐；刷新后会话仍在
  - cmd: 对导出骨架递归扫描仓库外项目名、preview 字段与密钥形态（名字清单见 qoder-trail/README.md §7，不落仓库）
    result: 项目名与 preview 字段零命中、无 token/口令形态明文；75 处仓库外路径落为 [REDACTED:external]
judgment:
  - 首页与登录的连通方式由人定夺为「首页优先」：AI 提议已登录访问 `/` 直接跳各自工作台，被驳回——门面页要让没登录的人也能看，登录后只把入口文案换成「进入工作台」，跳转仍由人点
  - 首页静态层整体移植为独立懒加载块，而不是并进入口：复刻画面的假界面（landingMocks）不该让登录页与三端工作台买单，实测只有 `/` 多下 14.12 kB
  - 首页 129 个局部 CSS 变量并入 `--eelab-*` 而不是保留两套：token 三处副本（design/、frontend/src/design/、主题层）一旦分叉就失去单一真相；`tokens.json` 升到 1.4.0 由 `build-tokens-css.mjs --check` 钉住
  - 复刻画面在 1080 断点被 `--lp-k` 放大到 1.075 发虚：不是把设计面改宽，而是给 `.frame` 加 `max-width` 并居中，放大封顶 1×——比缩小更失真的是放大
  - 首页轮播的视觉基线不用 mask 遮掉轮播区：改用 `emulateMedia({ reducedMotion: "reduce" })` 让轮播根本不启动、画面钉在第一张。遮罩会把动效缺陷一起藏进基线
  - 假界面数据的自洽由人逐条核对后打回重做：批阅 mock 出现「建议总分 78 而四维之和 67」「证据 4.2% 与正文表格 1.9% 矛盾」，进度表出现「已确认却只有 1/5 维度」；补齐第五维与三行数据后数字才与表格同源
  - 构建产物换 hash 导致用户旧标签页报 "Failed to fetch dynamically imported module"：人判为不是登录缺陷、不改代码兜底，用真种子端到端跑通登录链路取证并让用户硬刷新——给旧 chunk 做回退会掩盖真实故障
  - 侧栏「成绩与分析」404 的修法驳回 AI 首版（把菜单 key 写死成 `/teacher/analytics/1`）：侧栏不该知道某个实验存在；改为补无参路由给实验选择器，并加 `navigation.test.ts` 把「菜单 key 必有路由」钉成回归门槛
  - 首页文字里外部参考项目的名字一律不进仓库（含注释、文档、导出件），脱敏名单放在仓库之外——否则脱敏规则本身成了被脱敏对象的广告；代码全部由本会话 Qoder 重写，未照搬
pr: null
commits: []
receipt: null
```

本批次未触发部署，无 `phase: deploy` 条目与回执；PR 编号由后续条目按 §4 补链。

`site/web` 保持为早期探索稿不动它，首页的正式实现只在 `frontend/`（design-system 新增 §8.2 记录这条边界）。两件仍开：#72 真实 AI 供应商联调，#25 成绩反馈的进一步打磨按队列推进。

## T0016 · 真实模型供应商端到端联调与实测

```yaml
id: T0016
ts: 2026-11-25T15:40:00Z
line: A
issue: 72
refs: [11, 12, 13, 14, 15]
phase: dev
intent: 把评阅链路第一次对着真实模型供应商跑通并留数：补真 provider 契约测试（不发真实请求）、写可复现联调脚本与 runbook、对 5 份真实报告完成 上传→导入→批阅→复核→确认→发布 全链路，实测 单份10.4/22.3/32.1s、约6.9k+2.9k token/份、0 重试 0 限流、需人工 8/15 维度，回写 api-contract-draft §8.1 与 evidence-schema §5.1
session: 425228ab-13f4-4fe7-9277-1ca81aea6015
export:
  records: 543
  chain: b70db91da93ef62cee58d21aa3f853c28c12c1a8cd5f9211bf64b7854db24f89
  prompts: 3
  toolCalls: 164
outputs:
  - backend/tests/test_ai_provider_live_paths.py
  - deploy/scripts/live_ai_review.py
  - docs/ai-live-integration.md
  - docs/api-contract-draft.md
  - docs/evidence-schema.md
verify:
  - cmd: python qoder-trail/qoder_session_export.py --verify qoder-trail/sessions/425228ab-13f4-4fe7-9277-1ca81aea6015.skeleton.jsonl
    result: 链指纹与条目 export.chain 一致
  - cmd: cd backend && uv run pytest -q -k ai_provider_live_paths
    result: 7 passed（本地在 api 容器内按文件路径执行，pytest 临时装于容器；此命令为克隆后的等价入口）
  - cmd: sh deploy/scripts/seed.sh && python3 deploy/scripts/live_ai_review.py --dir <真实报告目录> --count 5
    result: 5/5 批阅成功并发布为批次；ai_model_call_logs 逐条 attempt=1
judgment:
  - 中转端点无默认 gpt-4o-mini：AI 用两个 flash 型号做真实补全冒烟后选 deepseek-v4.1-flash；qwen 系小 max_tokens 下正文为空（推理吃满），确认打分请求不设 max_tokens 才安全。流量改指第三方端点由人明确点名后才执行
  - 真实报告与 seed 账号的挂接取诚实口径：报告正文与原件是真的，学号落在 seed 账号上，issue 记录里如实注明，不冒充真实学籍
  - 导入撞 seed 的 PUBLISHED 状态锁：AI 驳回了自己第一版"换号重试"的含糊做法，查库确认 AWAITING_REVIEW 属可覆盖路径后改用 class2 账号
  - 旧复核会话绑 SUPERSEDED 结果导致 409：产品面没有"重开会话/重绑"入口，AI 在可丢弃的开发栈用一次性 SQL 重绑到最新真实结果并如实记为边界缺口，不借此改 schema
  - 成本单价保持 0：中转计费与官方不同，AI 拒绝按公开牌价编数，留待账单回填后 estimated_cost 才有意义
pr: null
commits: []
receipt: null
```

密钥只写进 `deploy/.env`（gitignore），提交物里零出现；导出件经红线自审（sk-/网关域名/学号姓名零命中）。真实产出与冻结 schema 无冲突，两份文档只做补注。演示站点要在评委面前真跑一次评阅，前置条件已由本条打通。

---

## T0017 · 真实报告复跑验证与评阅链路三项产品修复

```yaml
id: T0017
ts: 2026-11-26T14:23:34Z
line: A
issue: 72
refs: [10, 12, 13, 15]
phase: dev
intent: 用教师提供的真实学生报告把评阅链路再复跑验证并把迭代中暴露的链路问题修进产品：超时默认 60→120（实测单调用尾延迟 59.65s 贴旧上限）、结构化输出失败在网关 validator 处记 RETRY/FAILED 并可重试（修正 SQL 低估失败率）、已发布报告 start_review 放开 rebind；脚本 --skip-upload 按报告状态跳过 AI/复核并用 report_ids 反查 experiment_id。重启 worker 后作业 #14 5/5 零失败发布批次 #13，rebind 对 PUBLISHED 报告 /start 返回 200
session: a967eb17-c3b6-41c1-a15b-f92c2c8f24c1
export:
  records: 1520
  chain: e3d6fdc2bc255d560937c8d27ac1fd5c01bbd74e3c182af30e2faa9307b9a4fd
  prompts: 17
  toolCalls: 394
outputs:
  - deploy/scripts/live_ai_review.py
  - docs/ai-live-integration.md
  - qoder-trail/TRAIL.md
  - qoder-trail/sessions/a967eb17-c3b6-41c1-a15b-f92c2c8f24c1.skeleton.jsonl
  - qoder-trail/sessions/a967eb17-c3b6-41c1-a15b-f92c2c8f24c1.summary.md
verify:
  - cmd: python qoder-trail/qoder_session_export.py --verify qoder-trail/sessions/a967eb17-c3b6-41c1-a15b-f92c2c8f24c1.skeleton.jsonl
    result: 链指纹与条目 export.chain 一致（1520 条）
  - cmd: python deploy/scripts/live_ai_review.py --dir <真实报告目录> --count 5 --experiment-id 4 --student-start 11 --base-url http://127.0.0.1:8081
    result: 作业 #14 5/5 成功并发布批次 #13，需人工 6/15，单调用 max 59.65s 全 SUCCESS；另对 PUBLISHED 报告 83 调 /reviews/reports/83/start 返回 200 并重置 AWAITING_REVIEW（rebind 修复前为 409）
judgment:
  - 超时默认 60→120 取自实测尾延迟 59.65s 贴边而非拍脑袋，部署侧仍可用环境变量覆写；产品修复按 ONE-PR 规则各起一个 PR（超时 / 结构化输出 / rebind），脚本与文档另起一个
  - 结构化输出失败改在网关 validator 处记 RETRY/FAILED 并退避重试，只有校验通过才记 SUCCESS，修正 ai_model_call_logs 低估失败率；重试价值在 MODEL_CALL 重新调用，SCORING 对已缓存输出的语义聚合是确定性检查、越界维度仍按 StepPermanentError 落终局（与既有 test_unknown_dimension_key 契约一致，不改成 transient）
  - rebind 只放开 start_review 状态守卫允许 CONFIRMED/PUBLISHED 重开并重置回 AWAITING_REVIEW，不碰 schema；与既有 REVIEW_AI_RESULT_STALE 缺口同源
  - 宿主机 docker CLI 缺失：改经 Windows 命名管道直连 Docker Engine API 重启 celery worker（无 --reload，源码卷挂载但需重启才加载新代码），--base-url 显式走 nginx 8081、指标经 pymysql 直连，口径与容器内一致
  - 成本单价仍 0，待账单回填；密钥只进 deploy/.env，导出件经红线自审（sk-/网关域名/凭据零命中）
pr: null
commits: []
receipt: null
```

三项产品修复均已对着真实报告复跑验证不回归（作业 #14 全 SUCCESS），rebind 单独验证 200。本条只把脚本、文档与留痕产物收进一个 PR；超时 / 结构化输出 / rebind 三处后端改动按 ONE-PR 规则各自成 PR，引用同一会话快照。
