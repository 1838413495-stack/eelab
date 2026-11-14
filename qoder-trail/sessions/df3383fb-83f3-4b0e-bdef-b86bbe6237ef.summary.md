# Qoder 会话导出 · df3383fb-83f3-4b0e-bdef-b86bbe6237ef

| 锚点 | 值 |
|---|---|
| session | `df3383fb-83f3-4b0e-bdef-b86bbe6237ef` |
| 工作区 | `D--eelab` |
| 链指纹 | `cd036d86073cd1945e881e43e69d44718193024f030c1913b7ac6dfad5e23408` |
| 起始 | `b96d8040-64d3-487a-9cc5-e451891b8921` @ 2026-11-14T10:02:52.975Z |
| 终止 | `bd28a38c-e2ec-498b-9da0-eddd379a9717` @ 2026-11-14T10:29:10.704Z |
| 跨度 | 1577s |
| Qoder 版本 | `1.1.86-hotfix.4` |
| 分支 | `feat/qoder-trail` |
| 模型 | `auto` |

## 计量

- 人类提示：4
- 助手消息：222（含 99 个 thinking 块，只留长度与指纹，正文不外发）
- 工具调用：110 → Bash×45, Edit×25, Read×13, TaskUpdate×8, Grep×6, TaskCreate×4, AskUserQuestion×3, Write×3, mcp_call×2, mcp_get×1
- 工具结果：109，其中失败 4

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

- 分段文件 1 个，事件 3488 条，seq 单调 ✓

| 事件 | 次数 |
|---|---:|
| `hook.started` | 951 |
| `hook.finished` | 951 |
| `attachment.generator.finished` | 598 |
| `session.phase.finished` | 119 |
| `session.phase.started` | 117 |
| `tool.read.diagnostic` | 117 |
| `tool.requested` | 110 |
| `permission.resolved` | 109 |
| `tool.execution.finished` | 109 |
| `loop.iteration.started` | 100 |
| `loop.iteration.finished` | 99 |
| `tool.shell.started` | 44 |
| `tool.shell.finished` | 43 |
| `input.prompt.submitted` | 5 |
| `turn.started` | 5 |
| `input.prompt.received` | 4 |
| `turn.finished` | 4 |
| `permission.requested` | 3 |

## 人类提示索引

| # | 时间 | 字符 | sha256 | 预览 |
|---:|---|---:|---|---|
| 1 | 2026-11-14T10:02:52.975Z | 12 | `e4fe183e7b15` | （未导出） |
| 2 | 2026-11-14T10:09:12.726Z | 25 | `6c6df53a9be8` | （未导出） |
| 3 | 2026-11-14T10:12:30.443Z | 21 | `f9d2839a5cd1` | （未导出） |
| 4 | 2026-11-14T10:25:05.683Z | 2 | `23af634b2a24` | （未导出） |

## 复现

```bash
python qoder-trail/qoder_session_export.py --session df3383fb-83f3-4b0e-bdef-b86bbe6237ef
python qoder-trail/qoder_session_export.py --verify qoder-trail/sessions/df3383fb-83f3-4b0e-bdef-b86bbe6237ef.skeleton.jsonl
```
