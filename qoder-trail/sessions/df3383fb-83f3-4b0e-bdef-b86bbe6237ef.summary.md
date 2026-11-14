# Qoder 会话导出 · df3383fb-83f3-4b0e-bdef-b86bbe6237ef

| 锚点 | 值 |
|---|---|
| session | `df3383fb-83f3-4b0e-bdef-b86bbe6237ef` |
| 工作区 | `D--eelab` |
| 链指纹 | `6a39fb4bca50056ba567920121c30cfad6002997d8121d66645d37e56b84951a` |
| 起始 | `b96d8040-64d3-487a-9cc5-e451891b8921` @ 2026-11-14T10:02:52.975Z |
| 终止 | `2abff7dc-6961-4759-b701-9715cc3466af` @ 2026-11-14T10:23:17.802Z |
| 跨度 | 1224s |
| Qoder 版本 | `1.1.86-hotfix.4` |
| 分支 | `feat/qoder-trail` |
| 模型 | `auto` |

## 计量

- 人类提示：3
- 助手消息：166（含 73 个 thinking 块，只留长度与指纹，正文不外发）
- 工具调用：84 → Bash×32, Edit×21, Read×11, TaskUpdate×7, Grep×5, TaskCreate×4, AskUserQuestion×2, Write×2
- 工具结果：83，其中失败 4

> 本导出是结构骨架：正文以 sha256 表示，thinking 正文不外发。
> 能证明的是会话内事件的先后与父子关系、以及导出时刻的内容指纹；
> 不能单独证明代码由 AI 生成——需与 git、CI、Qoder Sites 发布回执交叉验证。

## 环境快照

```json
{
  "host": "breeze",
  "platform": "Windows-10-10.0.26200-SP0",
  "directories": [
    "D:\\eelab"
  ],
  "sessionSnapshot": {
    "workingDirectory": "D:\\eelab",
    "additionalWorkingDirectories": [],
    "isWorktree": false,
    "isGitRepo": true,
    "platform": "win32",
    "shell": "D:\\git\\Git\\bin\\bash.exe",
    "osVersion": "10.0.26200",
    "architecture": "x64",
    "nodeVersion": "v24.22.1"
  }
}
```

## 事件流交叉核对

- 分段文件 1 个，事件 2617 条，seq 单调 ✓

| 事件 | 次数 |
|---|---:|
| `hook.started` | 712 |
| `hook.finished` | 712 |
| `attachment.generator.finished` | 441 |
| `tool.read.diagnostic` | 99 |
| `session.phase.finished` | 93 |
| `session.phase.started` | 91 |
| `tool.requested` | 84 |
| `permission.resolved` | 83 |
| `tool.execution.finished` | 83 |
| `loop.iteration.started` | 73 |
| `loop.iteration.finished` | 72 |
| `tool.shell.started` | 31 |
| `tool.shell.finished` | 30 |
| `input.prompt.received` | 3 |
| `input.prompt.submitted` | 3 |
| `turn.started` | 3 |
| `permission.requested` | 2 |
| `turn.finished` | 2 |

## 人类提示索引

| # | 时间 | 字符 | sha256 | 预览 |
|---:|---|---:|---|---|
| 1 | 2026-11-14T10:02:52.975Z | 12 | `e4fe183e7b15` | （未导出） |
| 2 | 2026-11-14T10:09:12.726Z | 25 | `6c6df53a9be8` | （未导出） |
| 3 | 2026-11-14T10:12:30.443Z | 21 | `f9d2839a5cd1` | （未导出） |

## 复现

```bash
python qoder-trail/qoder_session_export.py --session df3383fb-83f3-4b0e-bdef-b86bbe6237ef
python qoder-trail/qoder_session_export.py --verify qoder-trail/sessions/df3383fb-83f3-4b0e-bdef-b86bbe6237ef.skeleton.jsonl
```
