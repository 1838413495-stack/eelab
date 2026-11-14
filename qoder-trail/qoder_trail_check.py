#!/usr/bin/env python3
"""校验 qoder-trail 的条目 schema、链指纹、脱敏与 commit trailer 一致性。

零依赖：CI runner 上不该为一个文档校验器先装工具链。
规范见 qoder-trail/README.md 第 8 节。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

REQUIRED_FIELDS = ("id", "ts", "line", "issue", "refs", "phase", "intent", "session", "export", "outputs", "verify", "judgment", "pr", "commits")
PHASES = {"dev", "review", "deploy", "fix", "spike"}
ID_RE = re.compile(r"^T\d{4}$")
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
PATHISH_RE = re.compile(r"[\w][\w./\-]*\.(?:py|jsonl|md|json|sh|ts|tsx|js|yml|yaml)")
SECRET_RE = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\bgh[pousr]_[A-Za-z0-9]{20,}|\bgithub_pat_[A-Za-z0-9_]{20,}"
    r"|\bAKIA[0-9A-Z]{16}|\bxox[baprs]-[A-Za-z0-9-]{10,}|\bsk-[A-Za-z0-9]{20,}|\bBearer\s+[A-Za-z0-9._~+/-]{16,}",
    re.IGNORECASE,
)

# 条目流在 T0004 从 docs/qoder-trail/ 搬到仓库根的 qoder-trail/。TRAIL.md 是 append-only，
# 历史条目的 outputs 与 verify.cmd 里仍写旧前缀且不许回改，存在性校验因此按此表换算前缀。
LEGACY_PREFIX = {"docs/qoder-trail/": "qoder-trail/"}
TRAIL_DIR = "qoder-trail"


def resolve_repo_path(root: Path, token: str) -> Path:
    for old, new in LEGACY_PREFIX.items():
        if token.startswith(old):
            return root / (new + token[len(old):])
    return root / token


def indent_of(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def scalar(text: str) -> Any:
    text = text.strip()
    if text in ("", "null", "~"):
        return None
    if text == "true":
        return True
    if text == "false":
        return False
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    if text.startswith("[") and text.endswith("]"):
        inner = text[1:-1].strip()
        return [] if not inner else [scalar(part) for part in inner.split(",")]
    return text.strip("'\"")


def split_kv(text: str) -> tuple[str, str | None]:
    match = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", text)
    if not match:
        raise ValueError(f"无法解析的行：{text!r}")
    key, value = match.group(1), match.group(2)
    return key, (None if value == "" else value)


def parse_block(lines: list[str], pos: int, min_indent: int) -> tuple[Any, int]:
    if pos >= len(lines) or indent_of(lines[pos]) < min_indent:
        return None, pos
    if lines[pos].strip().startswith("- "):
        return parse_seq(lines, pos, indent_of(lines[pos]))
    return parse_map(lines, pos, indent_of(lines[pos]))


def parse_map(lines: list[str], pos: int, indent: int) -> tuple[dict[str, Any], int]:
    out: dict[str, Any] = {}
    while pos < len(lines):
        line = lines[pos]
        cur = indent_of(line)
        if cur < indent or line.strip().startswith("- "):
            break
        if cur > indent:
            raise ValueError(f"缩进异常：{line!r}")
        key, value = split_kv(line.strip())
        if value is None:
            child, pos = parse_block(lines, pos + 1, indent + 1)
            out[key] = child if child is not None else {}
        else:
            out[key] = scalar(value)
            pos += 1
    return out, pos


def parse_seq(lines: list[str], pos: int, indent: int) -> tuple[list[Any], int]:
    out: list[Any] = []
    while pos < len(lines) and indent_of(lines[pos]) == indent and lines[pos].strip().startswith("- "):
        content = lines[pos].strip()[2:]
        try:
            key, value = split_kv(content)
        except ValueError:
            out.append(scalar(content))
            pos += 1
            continue
        item: dict[str, Any] = {}
        if value is None:
            child, pos = parse_block(lines, pos + 1, indent + 2)
            item[key] = child
        else:
            item[key] = scalar(value)
            pos += 1
        rest, pos = parse_map(lines, pos, indent + 2)
        item.update(rest)
        out.append(item)
    return out, pos


def parse_entries(markdown: str) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for number, block in enumerate(re.findall(r"^```yaml\n(.*?)^```", markdown, re.S | re.M), 1):
        lines = [line for line in block.split("\n") if line.strip() and not line.lstrip().startswith("#")]
        pos = 0
        while pos < len(lines):
            parsed, pos = parse_map(lines, pos, indent_of(lines[pos]))
            if parsed:
                parsed["_block"] = number
                entries.append(parsed)
    return entries


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def chain_digest(rows: list[dict[str, Any]]) -> str:
    acc = "qoder-trail-v1"
    for row in rows:
        acc = hashlib.sha256(f"{acc}\0{canonical(row)}".encode("utf-8")).hexdigest()
    return acc


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            rows.append(parsed)
    return rows


def repo_paths(text: str) -> list[str]:
    found = []
    for token in PATHISH_RE.findall(text):
        # 只认带目录分隔的仓库内路径：裸文件名与 <占位符>.jsonl 这类残片不参与存在性校验
        if "<" in token or "*" in token or "?" in token or "/" not in token or token.startswith("http"):
            continue
        found.append(token.lstrip("/"))
    return found


def trailer_rows(root: Path, since: str, until: str) -> list[dict[str, str]] | None:
    def run(*cmd: str) -> str:
        done = subprocess.run(cmd, cwd=root, capture_output=True, text=True, encoding="utf-8")
        return done.stdout if done.returncode == 0 else ""

    def resolvable(sha: str) -> bool:
        if not SHA_RE.match(sha or ""):
            return False
        # cat-file -e 只以退出码表态，成功时不写 stdout，不能拿输出判存在
        done = subprocess.run(["git", "cat-file", "-e", f"{sha}^{{commit}}"], cwd=root, capture_output=True)
        return done.returncode == 0

    # 两端都可解析才校验：新建分支的 before 是全零 SHA，此时宁可跳过，也不要退化成扫全历史刷一堆告警
    if not resolvable(since) or not resolvable(until):
        return None
    raw = run(
        "git",
        "log",
        "--no-merges",
        "--format=%H%x00"
        "%(trailers:key=Qoder-Trail,valueonly=true,only=true)%x01"
        "%(trailers:key=Qoder-Session,valueonly=true,only=true)%x1e",
        f"{since}..{until}",
    )
    rows: list[dict[str, str]] = []
    for record in raw.split("\x1e"):
        if not record.strip():
            continue
        sha, _, rest = record.partition("\x00")
        trail, _, session = rest.partition("\x01")
        rows.append({"sha": sha.strip(), "trail": trail.strip(), "session": session.strip()})
    return rows


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="校验 Qoder 留痕包")
    parser.add_argument("--root", default=".", help="仓库根目录")
    parser.add_argument("--since", default="", help="commit 范围起点 SHA（pull_request base）")
    parser.add_argument("--until", default="", help="commit 范围终点 SHA（pull_request head）")
    opt = parser.parse_args()

    root = Path(opt.root).resolve()
    trail_dir = root / TRAIL_DIR
    trail_md = trail_dir / "TRAIL.md"
    errors: list[str] = []
    warnings: list[str] = []

    if not trail_md.is_file():
        print(f"::error file={TRAIL_DIR}/TRAIL.md::未找到 TRAIL.md", file=sys.stderr)
        return 1
    try:
        entries = parse_entries(trail_md.read_text(encoding="utf-8"))
    except ValueError as exc:
        print(f"::error file={TRAIL_DIR}/TRAIL.md::条目解析失败：{exc}", file=sys.stderr)
        return 1
    if not entries:
        print(f"::error file={TRAIL_DIR}/TRAIL.md::没有可解析的条目", file=sys.stderr)
        return 1

    known_ids: set[str] = set()
    ids: list[str] = []
    sessions: dict[str, list[str]] = {}
    for entry in entries:
        entry_id = str(entry.get("id") or f"块#{entry['_block']}")
        missing = [key for key in REQUIRED_FIELDS if key not in entry]
        if missing:
            errors.append(f"[{entry_id}] 规则1：缺字段 {', '.join(missing)}")
            continue
        if not ID_RE.match(entry_id):
            errors.append(f"[{entry_id}] 规则1：id 不符合 T#### 形态")
        if entry.get("phase") not in PHASES:
            errors.append(f"[{entry_id}] phase 非法：{entry.get('phase')}")
        if not entry.get("judgment"):
            errors.append(f"[{entry_id}] judgment 为空：留痕必须记录人的取舍")
        if not [v for v in entry.get("verify") or [] if isinstance(v, dict) and v.get("cmd") and v.get("result")]:
            errors.append(f"[{entry_id}] verify 至少需要一项 cmd + result")
        if entry_id in known_ids:
            errors.append(f"[{entry_id}] 规则1：id 重复")
        known_ids.add(entry_id)
        ids.append(entry_id)
        sessions.setdefault(str(entry["session"]), []).append(entry_id)

        export = entry.get("export") or {}
        for key in ("records", "chain", "prompts", "toolCalls"):
            if key not in export:
                errors.append(f"[{entry_id}] export 缺 {key}")

        rel = f"{TRAIL_DIR}/sessions/{entry['session']}.skeleton.jsonl"
        skeleton = root / rel
        if not skeleton.is_file():
            errors.append(f"[{entry_id}] 规则3：缺少会话导出 {rel}")
            continue
        rows = read_jsonl(skeleton)
        # 一条会话可承载多个条目，共用同一份最终骨架；条目锚定"前 N 条"的折叠指纹。
        # 骨架逐条独立且 seq 取自已保留记录，因此前缀指纹不随后续增长而变。
        count = export.get("records")
        if not isinstance(count, int) or not 0 < count <= len(rows):
            errors.append(f"[{entry_id}] 规则2：export.records={count} 不在骨架的 {len(rows)} 条之内")
            continue
        prefix = rows[:count]
        digest = chain_digest(prefix)
        if str(export.get("chain")) != digest:
            errors.append(
                f"[{entry_id}] 规则2 file={rel}：export.chain={str(export.get('chain'))[:12]}… "
                f"与前 {count} 条重算的 {digest[:12]}… 不符"
            )
        prompts = sum(1 for r in prefix if r.get("kind") == "user" and r.get("channel") == "human")
        calls = sum(1 for r in prefix for b in r.get("blocks") or [] if isinstance(b, dict) and b.get("t") == "tool_use")
        if export.get("prompts") != prompts:
            errors.append(f"[{entry_id}] 规则2：export.prompts={export.get('prompts')}，前 {count} 条实际 {prompts}")
        if export.get("toolCalls") != calls:
            errors.append(f"[{entry_id}] 规则2：export.toolCalls={export.get('toolCalls')}，前 {count} 条实际 {calls}")

        for output in entry.get("outputs") or []:
            if isinstance(output, str) and not resolve_repo_path(root, output).exists():
                errors.append(f"[{entry_id}] 规则4：outputs 路径不存在：{output}")
        for item in entry.get("verify") or []:
            if isinstance(item, dict):
                for path in repo_paths(str(item.get("cmd", ""))):
                    if not resolve_repo_path(root, path).exists():
                        errors.append(f"[{entry_id}] 规则4：verify.cmd 引用了不存在的文件：{path}")

        if entry.get("phase") == "deploy":
            receipt = entry.get("receipt")
            if not receipt:
                errors.append(f"[{entry_id}] 规则5：phase=deploy 必须给出 receipt")
            elif not (root / str(receipt)).exists() and not (trail_dir / str(receipt)).exists():
                errors.append(f"[{entry_id}] 规则5：回执文件不存在：{receipt}")

    if ids != sorted(ids):
        errors.append(f"规则1：条目 id 未按递增顺序排列：{', '.join(ids)}")

    sessions_dir = trail_dir / "sessions"
    for skeleton in sorted(sessions_dir.glob("*.skeleton.jsonl")) if sessions_dir.is_dir() else []:
        text = skeleton.read_text(encoding="utf-8", errors="replace")
        session = skeleton.name.removesuffix(".skeleton.jsonl")
        if SECRET_RE.search(text):
            errors.append(f"规则7 file={skeleton.relative_to(root)}：命中密钥模式，禁止提交")
        if re.search(r'"[a-zA-Z]*[Pp]review"\s*:', text):
            errors.append(f"规则7 file={skeleton.relative_to(root)}：含 preview 字段，--preview 产物不得提交")
        if session not in sessions:
            warnings.append(f"{skeleton.name} 未被任何条目引用")

    rows = trailer_rows(root, opt.since, opt.until) if (opt.since or opt.until) else None
    if rows is None:
        warnings.append("规则6：跳过 commit trailer 校验（--since/--until 不可解析，本地或 workflow_dispatch 运行时属正常）")
    else:
        for row in rows:
            short = row["sha"][:8]
            if not row["trail"]:
                warnings.append(f"规则6：{short} 缺少 Qoder-Trail trailer")
                continue
            for value in row["trail"].splitlines():
                value = value.strip()
                if not value:
                    continue
                if value not in known_ids:
                    errors.append(f"规则6：{short} 的 Qoder-Trail={value} 在 TRAIL.md 中不存在")
            if row["session"]:
                owners = sessions.get(row["session"], [])
                if owners and not set(row["trail"].split()) & set(owners):
                    warnings.append(f"规则6：{short} 的 Qoder-Session 属于条目 {'/'.join(owners)}，与 trailer 引用的不一致")

    for warning in warnings:
        print(f"::warning::{warning}")
    for error in errors:
        print(f"::error::{error}")
    print(f"留痕校验：条目 {len(entries)}，错误 {len(errors)}，告警 {len(warnings)}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
