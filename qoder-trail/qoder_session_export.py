#!/usr/bin/env python3
"""导出 Qoder 会话转录的可审计骨架：保留结构与指纹，默认不落地任何正文。

正文以 sha256 表示，`--preview` 才输出脱敏后的前若干字符。
零依赖，只用标准库；留痕工具不该要求一台还没装 Node 的机器先装工具链。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PREVIEW_CHARS = 160
RECORD_KINDS = {"user", "assistant", "attachment", "runtime-config", "workspace-directories"}

SECRET_PATTERNS: list[tuple[re.Pattern[str], Any]] = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"), "[REDACTED:pem]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"), "[REDACTED:github-token]"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"), "[REDACTED:github-token]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED:aws-key]"),
    (re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"), "[REDACTED:slack-token]"),
    (re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"), "[REDACTED:api-key]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"), "[REDACTED:jwt]"),
    (
        re.compile(
            r"""(?<=[\s"'=(:])(password|passwd|secret|api[_-]?key|access[_-]?token|authorization)(\s*[=:]\s*)(\S+)""",
            re.IGNORECASE,
        ),
        lambda m: f"{m.group(1)}{m.group(2)}[REDACTED]",
    ),
    (re.compile(r"\bBearer\s+[A-Za-z0-9._~+/-]{16,}={0,3}", re.IGNORECASE), "Bearer [REDACTED]"),
]


def redact(text: str) -> str:
    out = str(text)
    for pattern, repl in SECRET_PATTERNS:
        out = pattern.sub(repl, out)
    return out


# 明文落盘的只有结构与路径类字段（正文一律 sha256），所以脱敏面就是这几处。
# 规则全部是结构判定，外加一份放在仓库之外的名字清单——清单不进仓库，
# 否则脱敏规则本身就成了被脱敏对象的广告。
HOME_PATH_RE = re.compile(
    r"[A-Za-z]:[\\/]+Users[\\/]+[^\\/'\"\s]+(?:[\\/]+[^\\/'\"\s]+)*"
    r"|[\\/]+home[\\/]+[^\\/'\"\s]+(?:[\\/]+[^\\/'\"\s]+)*",
    re.IGNORECASE,
)
CLIMB_PATH_RE = re.compile(r"(?:\.\.[\\/])+[^\\/'\"\s]*(?:[\\/]+[^\\/'\"\s]+)*")
QUOTED_RE = re.compile(r'("[^"]*"|\'[^\']*\')')
ABSOLUTE_RE = re.compile(r"^(?:[A-Za-z]:[\\/]|[/\\\\][a-zA-Z][/\\\\])")

REPO_ROOT: str | None = None
SCRUB_NAMES: tuple[str, ...] = ()


def normalize(path: str) -> str:
    text = path.replace("\\", "/")
    text = re.sub(r"^/([A-Za-z])/", r"\1:/", text)  # Git Bash 的 /d/proj 与 D:\proj 是同一个路径
    text = re.sub(r"[\\/]+", "/", text)
    return text.rstrip("/").lower()


def is_external_path(value: str) -> bool:
    if not REPO_ROOT or not ABSOLUTE_RE.match(value):
        return False
    return not normalize(value).startswith(normalize(REPO_ROOT))


def scrub(value: str) -> str:
    out = str(value)
    for name in SCRUB_NAMES:
        out = out.replace(name, "[REDACTED:external]")
    out = CLIMB_PATH_RE.sub("[REDACTED:external]", out)
    out = HOME_PATH_RE.sub("[REDACTED:home]", out)
    parts = QUOTED_RE.split(out)
    for index, part in enumerate(parts):
        if not part or part[0] not in "\"'":
            continue
        inner = part[1:-1]
        if is_external_path(inner):
            parts[index] = f'{part[0]}[REDACTED:external]{part[0]}'
    return "".join(parts)


def scrub_value(value: Any) -> str:
    """单值字段（路径、URL、标题）走整值判定：命中外部/上溯/家目录就整体替换。
    只擦首段会留下 \\public\\favicon.svg 这类残骸，反而把目录结构讲得更清楚。"""
    text = str(value)
    if any(name in text for name in SCRUB_NAMES) or is_external_path(text) or text.startswith(".."):
        return "[REDACTED:external]"
    if HOME_PATH_RE.search(text):
        return "[REDACTED:home]"
    return scrub(text)


def scrub_deep(value: Any) -> Any:
    if isinstance(value, str):
        return scrub(value)
    if isinstance(value, list):
        return [scrub_deep(item) for item in value]
    if isinstance(value, dict):
        return {key: scrub_deep(item) for key, item in value.items()}
    return value


def load_scrub_names() -> tuple[str, ...]:
    env = os.environ.get("TRAIL_SCRUB_NAMES", "")
    names = [item.strip() for item in env.split(",") if item.strip()]
    listing = Path.home() / ".qoder-cn" / "trail-scrub.txt"
    if listing.is_file():
        names += [line.strip() for line in listing.read_text(encoding="utf-8").splitlines() if line.strip()]
    return tuple(dict.fromkeys(names))


def sha(value: Any) -> str:
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def to_ms(value: Any) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp() * 1000
        except ValueError:
            return None
    return None


def iso(value: Any) -> str | None:
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000, tz=timezone.utc).isoformat()
    if isinstance(value, str):
        return value
    return None


def data_dir() -> Path:
    env = os.environ.get("QODER_HOME") or os.environ.get("QODERCN_HOME")
    return Path(env) if env else Path.home() / ".qoder-cn"


def slug_of(cwd: str) -> str:
    # Qoder 用字符替换生成目录名：D:\\proj -> D--proj
    return re.sub(r"[:\\/]", "-", str(cwd)).rstrip("-")


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    with path.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                parsed = json.loads(line)
            except json.JSONDecodeError:
                # 末行可能因进程中断而未写完，跳过而不是让整个导出失败
                continue
            if isinstance(parsed, dict):
                records.append(parsed)
    return records


def session_index(root: Path) -> list[dict[str, Any]]:
    projects = root / "projects"
    if not projects.is_dir():
        return []
    found: list[dict[str, Any]] = []
    for slug_dir in sorted(projects.iterdir()):
        if not slug_dir.is_dir():
            continue
        for file in sorted(slug_dir.glob("*.jsonl")):
            records = read_jsonl(file)
            stamps = [iso(r.get("timestamp")) for r in records if to_ms(r.get("timestamp")) is not None]
            if not stamps:
                continue
            found.append(
                {
                    "slug": slug_dir.name,
                    "sessionId": file.stem,
                    "file": file,
                    "bytes": file.stat().st_size,
                    "records": len(records),
                    "humanPrompts": sum(1 for r in records if r.get("type") == "user" and r.get("humanInput")),
                    "startedAt": min(stamps, key=lambda s: to_ms(s) or 0),
                    "endedAt": max(stamps, key=lambda s: to_ms(s) or 0),
                }
            )
    return sorted(found, key=lambda s: s["endedAt"], reverse=True)


def block_of(block: Any) -> dict[str, Any]:
    kind = block.get("type") if isinstance(block, dict) else None
    out: dict[str, Any] = {"t": kind or "unknown"}
    if kind == "tool_use":
        out["name"] = block.get("name")
        out["id"] = block.get("id")
        out["inputSha"] = sha(canonical(block.get("input") or {}))
        out["inputKeys"] = sorted((block.get("input") or {}).keys())
        return out

    if kind == "text":
        text = block.get("text")
    elif kind == "thinking":
        text = block.get("thinking")
    elif kind == "tool_result":
        content = block.get("content")
        text = content if isinstance(content, str) else canonical(content if content is not None else "")
    else:
        text = None
    if text is None:
        return out

    out["chars"] = len(text)
    out["sha256"] = sha(text)
    if kind == "thinking":
        # 只留长度与指纹，不外发推理正文。Qoder 的 thinking.signature 实测恒为空串，
        # 转录本身不携带任何服务端签名，可信度靠本地父子链加外部锚点，不靠签名。
        return out
    if kind == "tool_result":
        out["forToolUse"] = block.get("tool_use_id")
        out["isError"] = bool(block.get("is_error"))
    out["preview"] = re.sub(r"\s+", " ", redact(text)).strip()[:PREVIEW_CHARS]
    return out


RESULT_FIELDS = ("exitCode", "interrupted", "isError", "durationSeconds", "stdout", "stderr", "command", "query", "url", "title")


def skeletonize(records: list[dict[str, Any]], with_preview: bool) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for seq, rec in enumerate(records):
        kind = rec.get("type")
        if kind not in RECORD_KINDS:
            continue
        node: dict[str, Any] = {
            "seq": len(out),
            "uuid": rec.get("uuid"),
            "parentUuid": rec.get("parentUuid"),
            "ts": iso(rec.get("timestamp")),
            "kind": kind,
        }
        for src, dst in (("sessionId", "sessionId"), ("gitBranch", "branch"), ("cwd", "cwd"), ("version", "qoder")):
            if rec.get(src):
                node[dst] = rec[src]
        if isinstance(rec.get("isSidechain"), bool):
            node["sidechain"] = rec["isSidechain"]

        if kind == "user":
            if rec.get("humanInput"):
                node["channel"] = "human"
            else:
                node["channel"] = "tool_result"
                if rec.get("sourceToolAssistantUUID"):
                    node["sourceAssistant"] = rec["sourceToolAssistantUUID"]
            if rec.get("promptId"):
                node["promptId"] = rec["promptId"]
        elif kind == "assistant":
            message = rec.get("message") or {}
            node["model"] = message.get("model")
            node["stopReason"] = message.get("stop_reason")
            node["responseGroup"] = rec.get("responseGroupId")
        elif kind == "runtime-config":
            node["model"] = rec.get("model")
            node["reasoningEffort"] = rec.get("reasoningEffort")
            node["contextWindow"] = rec.get("contextWindow")
        elif kind == "workspace-directories":
            node["directories"] = [scrub_value(item) for item in (rec.get("directories") or [])]
        elif kind == "attachment":
            attachment = rec.get("attachment") or {}
            node["attachmentKind"] = attachment.get("type")
            if attachment.get("snapshot"):
                node["snapshot"] = scrub_deep(attachment["snapshot"])

        content = (rec.get("message") or {}).get("content")
        if isinstance(content, list):
            blocks = [block_of(b) for b in content]
        elif isinstance(content, str) and content:
            blocks = [{"t": "text", "chars": len(content), "sha256": sha(content)}]
        else:
            blocks = []
        if blocks:
            node["blocks"] = blocks if with_preview else [{k: v for k, v in b.items() if k != "preview"} for b in blocks]

        if kind == "user" and isinstance(rec.get("toolUseResult"), dict):
            raw = rec["toolUseResult"]
            compact: dict[str, Any] = {}
            for field in RESULT_FIELDS:
                value = raw.get(field)
                if value is None:
                    continue
                if field in ("stdout", "stderr"):
                    text = str(value)
                    compact[f"{field}Chars"] = len(text)
                    compact[f"{field}Sha256"] = sha(text)
                elif field == "command":
                    compact["command"] = scrub(redact(str(value)))
                elif field in ("query", "url", "title"):
                    compact[field] = scrub_value(value)
                else:
                    compact[field] = value
            if isinstance(raw.get("file"), dict) and raw["file"].get("filePath"):
                compact["filePath"] = scrub_value(raw["file"]["filePath"])
            if compact:
                node["result"] = compact
        out.append(node)
    return out


def chain_digest(skeleton: list[dict[str, Any]]) -> str:
    acc = "qoder-trail-v1"
    for node in skeleton:
        acc = sha(f"{acc}\0{canonical(node)}")
    return acc


def telemetry(root: Path, slug: str, session_id: str) -> dict[str, Any]:
    seg_dir = root / "logs" / "sessions" / slug / session_id / "segments"
    if not seg_dir.is_dir():
        return {"available": False}
    events: list[dict[str, Any]] = []
    segments = sorted(seg_dir.glob("*.jsonl"))
    for segment in segments:
        events.extend(read_jsonl(segment))
    counts: dict[str, int] = {}
    monotonic = True
    prev = -1
    for event in events:
        key = str(event.get("type"))
        counts[key] = counts.get(key, 0) + 1
        seq = event.get("seq")
        if isinstance(seq, int):
            if seq <= prev:
                monotonic = False
            prev = seq
    return {"available": True, "events": len(events), "segments": len(segments), "seqMonotonic": monotonic, "counts": counts}


def stats(skeleton: list[dict[str, Any]]) -> dict[str, Any]:
    tools: dict[str, int] = {}
    counters = {"human": 0, "assistant": 0, "toolResults": 0, "errors": 0, "thinking": 0}
    models: list[str] = []
    for node in skeleton:
        if node["kind"] == "assistant":
            counters["assistant"] += 1
            if node.get("model") and node["model"] not in models:
                models.append(node["model"])
        if node["kind"] == "user" and node.get("channel") == "human":
            counters["human"] += 1
        if node["kind"] == "user" and node.get("channel") == "tool_result":
            counters["toolResults"] += 1
            result = node.get("result") or {}
            if any(b.get("isError") for b in node.get("blocks", [])) or result.get("isError") or result.get("exitCode"):
                counters["errors"] += 1
        for block in node.get("blocks", []):
            if block.get("t") == "tool_use":
                name = str(block.get("name"))
                tools[name] = tools.get(name, 0) + 1
            elif block.get("t") == "thinking":
                counters["thinking"] += 1
    return {**counters, "tools": tools, "models": models}


def render_summary(meta: dict[str, Any], skeleton: list[dict[str, Any]], tel: dict[str, Any]) -> str:
    s = stats(skeleton)
    stamped = [n for n in skeleton if n.get("ts")]
    anchored = [n for n in skeleton if n.get("uuid") and n.get("ts")] or stamped
    first = anchored[0] if anchored else {}
    last = anchored[-1] if anchored else {}
    env = next((n for n in skeleton if n.get("snapshot")), {})
    dirs = next((n for n in skeleton if n["kind"] == "workspace-directories"), {})
    calls = sum(s["tools"].values())
    lines = [
        f"# Qoder 会话导出 · {meta['sessionId']}",
        "",
        "| 锚点 | 值 |",
        "|---|---|",
        f"| session | `{meta['sessionId']}` |",
        f"| 工作区 | `{meta['slug']}` |",
        f"| 链指纹 | `{meta['chainDigest']}` |",
        f"| 起始 | `{first.get('uuid')}` @ {first.get('ts')} |",
        f"| 终止 | `{last.get('uuid')}` @ {last.get('ts')} |",
        f"| 跨度 | {meta['spanSeconds']}s |",
        f"| Qoder 版本 | `{meta['qoderVersion']}` |",
        f"| 分支 | {', '.join(f'`{b}`' for b in meta['branches'])} |",
        f"| 模型 | {', '.join(f'`{m}`' for m in s['models']) or '?'} |",
        "",
        "## 计量",
        "",
        f"- 人类提示：{s['human']}",
        f"- 助手消息：{s['assistant']}（含 {s['thinking']} 个 thinking 块，只留长度与指纹，正文不外发）",
        f"- 工具调用：{calls}" + (" → " + ", ".join(f"{k}×{v}" for k, v in sorted(s["tools"].items(), key=lambda kv: -kv[1])) if calls else ""),
        f"- 工具结果：{s['toolResults']}，其中失败 {s['errors']}",
        "",
        "> 本导出是结构骨架：正文以 sha256 表示，thinking 正文不外发。",
        "> 能证明的是会话内事件的先后与父子关系、以及导出时刻的内容指纹；",
        "> 不能单独证明代码由 AI 生成——需与 git、CI、Qoder Sites 发布回执交叉验证。",
        "",
        "## 环境快照",
        "",
        "```json",
        json.dumps(
            {
                "host": f"host-{sha(platform.node())[:12]}",
                "platform": platform.platform(),
                "directories": dirs.get("directories", []),
                "sessionSnapshot": env.get("snapshot"),
            },
            ensure_ascii=False,
            indent=2,
        ),
        "```",
        "",
        "## 事件流交叉核对",
        "",
    ]
    if tel.get("available"):
        flag = "seq 单调 ✓" if tel["seqMonotonic"] else "**seq 非单调 ✗**"
        lines.append(f"- 分段文件 {tel['segments']} 个，事件 {tel['events']} 条，{flag}")
        lines.append("")
        lines += ["| 事件 | 次数 |", "|---|---:|"]
        lines += [f"| `{k}` | {v} |" for k, v in sorted(tel["counts"].items(), key=lambda kv: -kv[1])]
    else:
        lines.append("- 未找到 `logs/sessions` 事件流，无法交叉核对")
    lines.append("")

    prompts = [n for n in skeleton if n["kind"] == "user" and n.get("channel") == "human"]
    if prompts:
        lines += ["## 人类提示索引", "", "| # | 时间 | 字符 | sha256 | 预览 |", "|---:|---|---:|---|---|"]
        for i, p in enumerate(prompts, 1):
            block = (p.get("blocks") or [{}])[0]
            preview = str(block.get("preview", "（未导出）")).replace("|", "\\|") if meta["preview"] else "（未导出）"
            lines.append(f"| {i} | {p.get('ts')} | {block.get('chars', 0)} | `{str(block.get('sha256', ''))[:12]}` | {preview} |")
        lines.append("")

    lines += [
        "## 复现",
        "",
        "```bash",
        f"python qoder-trail/qoder_session_export.py --session {meta['sessionId']}{' --preview' if meta['preview'] else ''}",
        f"python qoder-trail/qoder_session_export.py --verify qoder-trail/sessions/{meta['sessionId']}.skeleton.jsonl",
        "```",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="导出 Qoder 会话转录骨架作为留痕证据")
    parser.add_argument("--session", help="会话 UUID")
    parser.add_argument("--project", help="工作区目录名，如 D--eelab")
    parser.add_argument("--latest", action="store_true", help="取最近结束的会话")
    parser.add_argument("--list", action="store_true", help="列出全部会话")
    parser.add_argument("--out", default=str(Path("qoder-trail") / "sessions"))
    parser.add_argument("--preview", action="store_true", help="额外导出脱敏后的文本预览")
    parser.add_argument("--verify", help="重算指定 skeleton 文件的链指纹")
    parser.add_argument("--limit", type=int, default=25)
    opt = parser.parse_args()

    root = data_dir()
    if not (root / "projects").is_dir():
        print(f"未找到 Qoder 数据目录：{root}", file=sys.stderr)
        return 2

    if opt.verify:
        path = Path(opt.verify)
        skeleton = read_jsonl(path)
        print(f"{path.name} 记录 {len(skeleton)} 条，链指纹 {chain_digest(skeleton)}")
        return 0

    sessions = session_index(root)
    if opt.list or not (opt.session or opt.project or opt.latest):
        print(f"{len(sessions)} 个会话（{root}）\n")
        for item in sessions[: opt.limit]:
            print(
                f"{item['sessionId']}  {item['slug'][:34]:<34} 提示{item['humanPrompts']:>3}  "
                f"记录{item['records']:>5}  {item['startedAt']}  {item['bytes'] // 1024}KB"
            )
        return 0

    hit = (
        next((s for s in sessions if s["sessionId"] == opt.session), None)
        if opt.session
        else next((s for s in sessions if s["slug"] == opt.project), None)
        if (opt.project and not opt.latest)
        else sessions[0] if sessions else None
    )
    if not hit:
        print(f"未找到会话：{opt.session or opt.project}", file=sys.stderr)
        return 2

    global REPO_ROOT, SCRUB_NAMES
    records = read_jsonl(Path(hit["file"]))
    cwds = [str(rec["cwd"]) for rec in records if rec.get("cwd")]
    REPO_ROOT = max(set(cwds), key=cwds.count) if cwds else None
    SCRUB_NAMES = load_scrub_names()
    skeleton = skeletonize(records, opt.preview)
    tel = telemetry(root, hit["slug"], hit["sessionId"])
    branches = sorted({n["branch"] for n in skeleton if n.get("branch")})
    span = int(((to_ms(hit["endedAt"]) or 0) - (to_ms(hit["startedAt"]) or 0)) / 1000)
    meta = {
        "sessionId": hit["sessionId"],
        "slug": hit["slug"],
        "preview": bool(opt.preview),
        "chainDigest": chain_digest(skeleton),
        "qoderVersion": next((n["qoder"] for n in skeleton if n.get("qoder")), None),
        "branches": branches,
        "spanSeconds": span,
    }

    out_dir = Path(opt.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    skeleton_path = out_dir / f"{hit['sessionId']}.skeleton.jsonl"
    summary_path = out_dir / f"{hit['sessionId']}.summary.md"
    skeleton_path.write_text("".join(canonical(n) + "\n" for n in skeleton), encoding="utf-8")
    summary_path.write_text(render_summary(meta, skeleton, tel), encoding="utf-8")

    print(
        json.dumps(
            {
                "session": hit["sessionId"],
                "slug": hit["slug"],
                "records": len(skeleton),
                "chainDigest": meta["chainDigest"],
                "preview": meta["preview"],
                "out": [str(skeleton_path), str(summary_path)],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
