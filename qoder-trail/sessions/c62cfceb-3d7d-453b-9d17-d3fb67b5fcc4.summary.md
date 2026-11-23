# Qoder 会话导出 · c62cfceb-3d7d-453b-9d17-d3fb67b5fcc4

| 锚点 | 值 |
|---|---|
| session | `c62cfceb-3d7d-453b-9d17-d3fb67b5fcc4` |
| 工作区 | `D--VS-Code---eelab` |
| 链指纹 | `871c532c6dfb927096698cb814b0d7c33f64fca0b81f5b8ae7542f4672e11d8c` |
| 起始 | `74d6b669-3080-4a01-8a64-3a164ba11b72` @ 2026-11-23T10:41:38.720Z |
| 终止 | `9c7ea33f-e788-4ecd-8df8-b8f01cbbe018` @ 2026-11-23T15:35:11.498Z |
| 跨度 | 17613s |
| Qoder 版本 | `1.1.86-hotfix.4` |
| 分支 | `feat/content-blocks` |
| 模型 | `<synthetic>`, `auto` |

## 计量

- 人类提示：12
- 助手消息：1586（含 622 个 thinking 块，只留长度与指纹，正文不外发）
- 工具调用：683 → Bash×299, mcp_call×116, Edit×109, Read×66, TaskUpdate×30, Grep×19, TaskCreate×18, Write×15, AskUserQuestion×3, mcp_get×3, TaskStop×2, Glob×2, SearchWorkspace×1
- 工具结果：685，其中失败 29

> 本导出是结构骨架：正文以 sha256 表示，thinking 正文不外发。
> 能证明的是会话内事件的先后与父子关系、以及导出时刻的内容指纹；
> 不能单独证明代码由 AI 生成——需与 git、CI、Qoder Sites 发布回执交叉验证。

## 环境快照

```json
{
  "host": "LAPTOP-4LUALMTE",
  "platform": "Windows-10-10.0.26200-SP0",
  "directories": [
    "D:\\VS Code项目\\eelab"
  ],
  "sessionSnapshot": {
    "workingDirectory": "D:\\VS Code项目\\eelab",
    "additionalWorkingDirectories": [],
    "isWorktree": false,
    "isGitRepo": true,
    "platform": "win32",
    "shell": "D:\\Git\\bin\\bash.exe",
    "osVersion": "10.0.26200",
    "architecture": "x64",
    "nodeVersion": "v24.22.1"
  }
}
```

## 事件流交叉核对

- 分段文件 1 个，事件 21951 条，seq 单调 ✓

| 事件 | 次数 |
|---|---:|
| `hook.started` | 6022 |
| `hook.finished` | 6022 |
| `attachment.generator.finished` | 3762 |
| `tool.read.diagnostic` | 752 |
| `tool.requested` | 691 |
| `permission.resolved` | 691 |
| `tool.execution.finished` | 690 |
| `session.phase.finished` | 683 |
| `session.phase.started` | 679 |
| `loop.iteration.started` | 635 |
| `loop.iteration.finished` | 631 |
| `tool.shell.started` | 297 |
| `tool.shell.finished` | 294 |
| `input.prompt.submitted` | 20 |
| `turn.started` | 20 |
| `turn.finished` | 19 |
| `input.prompt.received` | 12 |
| `compression.progress` | 12 |
| `tool.shell.backgrounded` | 8 |
| `fork.agent.started` | 4 |
| `fork.agent.completed` | 4 |
| `permission.requested` | 3 |

## 人类提示索引

| # | 时间 | 字符 | sha256 | 预览 |
|---:|---|---:|---|---|
| 1 | 2026-11-23T10:41:38.720Z | 2039 | `ec399c5ad813` | （未导出） |
| 2 | 2026-11-23T10:43:42.445Z | 2039 | `ec399c5ad813` | （未导出） |
| 3 | 2026-11-23T10:44:05.581Z | 2039 | `ec399c5ad813` | （未导出） |
| 4 | 2026-11-23T10:46:41.442Z | 2039 | `ec399c5ad813` | （未导出） |
| 5 | 2026-11-23T12:13:53.880Z | 676 | `4a640e0c2883` | （未导出） |
| 6 | 2026-11-23T12:39:14.500Z | 10 | `e446a1667daa` | （未导出） |
| 7 | 2026-11-23T14:43:07.515Z | 0 | `` | （未导出） |
| 8 | 2026-11-23T14:48:44.728Z | 6 | `1aaf6cb758bb` | （未导出） |
| 9 | 2026-11-23T14:50:03.214Z | 8 | `fbca155fb304` | （未导出） |
| 10 | 2026-11-23T15:29:33.492Z | 89 | `dbe69fbd7894` | （未导出） |
| 11 | 2026-11-23T15:30:43.134Z | 31 | `3c9c6914f61a` | （未导出） |
| 12 | 2026-11-23T15:31:44.079Z | 14 | `d3140018e4f8` | （未导出） |

## 复现

```bash
python qoder-trail/qoder_session_export.py --session c62cfceb-3d7d-453b-9d17-d3fb67b5fcc4
python qoder-trail/qoder_session_export.py --verify qoder-trail/sessions/c62cfceb-3d7d-453b-9d17-d3fb67b5fcc4.skeleton.jsonl
```
