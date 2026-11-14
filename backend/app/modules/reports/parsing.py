"""报告解析接缝与内置结构校验（issue #9）。

本模块**不做文档解析**，它定的是"一份提交的正文要怎么变成可评阅的结构"这件事的接缝：
#11 按来源登记解析器（PDF/Word 的版面还原、图片与表格抽取），登记完不需要改状态机、
队列或异常处理——那是 #9 已经交付的骨架。

两条口径：

- **按来源登记，不按阶段登记**。在线报告与导入文件的"解析"根本不是同一件事：前者是校验
  编辑器已经写好的结构化正文，后者是把二进制还原成结构。用同一个阶段名登记会让两个实现互相覆盖。
- **没登记的来源判 ``REPORT_PARSE_UNWIRED`` 异常**，不静默放行。#9 交付期只有 ONLINE 有实现，
  导入的报告因此带着异常进待复核队列；#11 上线后教师点一次"重新解析"就补算完，不需要回填数据。

内置校验器只查**结构完整性**（能不能被下游定位与评分），不查**写得够不够**：必填章节留空是
评分问题，交给 #12/#13；章节整个缺席才是结构问题，因为证据定位没有锚点。把两件事分开，
异常队列里出现的才都是教师真需要处理的东西。
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Final

from app.modules.experiments.service import SectionSpec
from app.modules.reports.errors import ParseFailure
from app.modules.reports.models import ReportSource

#: 正文里承载章节的字段名；编辑器（#21/#22）与解析器（#11）都以此为准。
SECTIONS_KEY: Final = "sections"

#: 单个 section 的键上限，与 ``report_template_sections.key`` 对齐，证据定位才不会出现寻不到的键。
MAX_SECTION_KEY_LENGTH: Final = 64


@dataclass(frozen=True, slots=True)
class ParseContext:
    """一次解析所需的最小输入，全部按 ID 取值，不穿越事务边界。

    ``sections`` 是提交那一刻生效模板的章节定义（#9 的提交入口负责取好并钉进版本），
    解析器因此不需要再去读实验任务，#11 的批处理也不会为每份报告重复查询模板。
    """

    report_id: int
    version: int
    source: ReportSource
    content: dict[str, object]
    file_id: int | None
    sections: tuple[SectionSpec, ...]


@dataclass(frozen=True, slots=True)
class ParseOutcome:
    """解析结论。

    ``failure`` 是要落进 ``report_anomalies.error_code`` 的口径，``reason`` 只进日志与异常备注：
    异常行要能被前端按码分支，所以库里只存码，不存供应商或解析器的原文。

    ``retryable`` 是给 #11 的瞬时失败留的口子——版面还原撞上对象存储抖动值得重试一次，
    而"这份 PDF 根本不是报告"重试一百次也是那个结果。缺省不可重试：结构问题由教师
    修好文件或退回学生之后再重解析，队列自己转圈只会烧预算。
    """

    ok: bool
    failure: str | None = None
    reason: str | None = None
    retryable: bool = False
    #: #11 解析导入原件后产出的结构化正文；在线报告校验无需回填，保持 ``None``。
    content: dict[str, object] | None = None

    @staticmethod
    def failed(failure: ParseFailure, reason: str, *, retryable: bool = False) -> ParseOutcome:
        return ParseOutcome(ok=False, failure=failure.value, reason=reason, retryable=retryable)


SourceParser = Callable[[ParseContext], ParseOutcome]
_PARSERS: dict[ReportSource, SourceParser] = {}


def register(source: ReportSource) -> Callable[[SourceParser], SourceParser]:
    """按来源登记解析器：``@register(ReportSource.IMPORTED)``。

    重复登记直接报错——两个模块静默互相覆盖，排查成本远高于启动时炸一次。
    """

    def decorator(fn: SourceParser) -> SourceParser:
        existing = _PARSERS.get(source)
        if existing is not None:
            raise RuntimeError(f"{source.value} 的解析器已被 {existing.__qualname__} 登记")
        _PARSERS[source] = fn
        return fn

    return decorator


def parser_for(source: ReportSource) -> SourceParser | None:
    return _PARSERS.get(source)


def clear_parsers() -> None:
    """清空登记表，只给测试用。"""
    _PARSERS.clear()


def wired_sources() -> tuple[ReportSource, ...]:
    return tuple(source for source in ReportSource if source in _PARSERS)


def parse(ctx: ParseContext) -> ParseOutcome:
    """派发到该来源的解析器；没登记就是未接通，不猜一个"大概能算"的默认实现。"""
    parser = _PARSERS.get(ctx.source)
    if parser is None:
        return ParseOutcome.failed(
            ParseFailure.UNWIRED,
            f"{ctx.source.value} 还没有登记解析器（#11 接入前的现状）",
        )
    return parser(ctx)


# ---------------------------------------------------------------------- 正文工具


def content_bytes(content: object) -> int:
    """正文序列化后的字节数，用于容量闸（不是精确的存储占用，但口径稳定可比）。"""
    return len(json.dumps(content, ensure_ascii=False, default=str).encode())


def flatten_text(content: object) -> str:
    """把正文压成一段可比较的纯文本：按 key 排序取所有字符串叶子。

    排序是为了让"同样的内容不同的块顺序"算成同一段文字——重复提交判据关心的是学生有没有改过，
    而不是编辑器有没有把块重新排一遍。
    """
    parts: list[str] = []

    def walk(node: object) -> None:
        if isinstance(node, str):
            parts.append(node)
        elif isinstance(node, Mapping):
            for key in sorted(node):
                parts.append(str(key))
                walk(node[key])
        elif isinstance(node, (list, tuple)):
            for item in node:
                walk(item)

    walk(content)
    return " ".join(parts)


def similarity(left: object, right: object) -> float:
    """两段正文的字符二元组 Dice 系数（0–1）。

    不引第三方相似度库：这里要的是"改了几个字"这种粗粒度判断，而二元组系数对中英文都成立，
    代价是 O(n) 内存。真要换成编辑距离或向量相似度时，只需要替换这一个函数。
    """
    a = _bigrams(flatten_text(left))
    b = _bigrams(flatten_text(right))
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    overlap = sum(min(a[key], b[key]) for key in set(a) & set(b))
    total = sum(a.values()) + sum(b.values())
    return 2 * overlap / total


def _bigrams(text: str) -> dict[str, int]:
    """去空白后取字符二元组；长度不足 2 的文本退化成单字，免得一段话比不出相似度。"""
    compact = "".join(text.split())
    if len(compact) < 2:
        return dict.fromkeys(compact, 1)
    counts: dict[str, int] = {}
    for index in range(len(compact) - 1):
        pair = compact[index : index + 2]
        counts[pair] = counts.get(pair, 0) + 1
    return counts


_IGNORED_SECTION_KEYS: Final = frozenset(
    {
        "key",
        "title",
        "block_id",
        "id",
        "kind",
        "type",
        "page",
        "bbox",
        "section_hint",
        "section_key",
        "file_id",
        "language",
        "style",
        "attrs",
        "marks",
        "metadata",
    }
)


def section_plain_text(section_node: object) -> str:
    """按深度优先遍历提取单个章节的纯文本（块与块之间用 ``\\n`` 拼接，Unicode 码点口径）。

    兼容三种形态：
    - 简单文本对象：``{"text": "..."}``
    - #11 解析出的块数组：``{"blocks": [{"block_id": ..., "content": "..."}, ...]}``
    - Tiptap / ProseMirror 节点树：``{"type": "doc", "content": [{"type": "paragraph", ...}]}``
    """
    blocks: list[str] = []

    def inline_text(node: object) -> str:
        if isinstance(node, str):
            return node
        if isinstance(node, Mapping):
            if isinstance(node.get("text"), str) and "content" not in node:
                return str(node["text"])
            parts: list[str] = []
            for key in ("text", "content", "latex", "code", "caption", "excerpt"):
                if key in node:
                    parts.append(inline_text(node[key]))
            return "".join(parts)
        if isinstance(node, (list, tuple)):
            return "".join(inline_text(item) for item in node)
        return ""

    def walk(node: object) -> None:
        if isinstance(node, str):
            if node:
                blocks.append(node)
            return
        if isinstance(node, Mapping):
            node_type = node.get("type")
            if node_type == "text" and isinstance(node.get("text"), str):
                if node["text"]:
                    blocks.append(node["text"])
                return
            if node_type in {"paragraph", "heading", "codeBlock"} and "content" in node:
                text = inline_text(node["content"])
                if text:
                    blocks.append(text)
                return
            if isinstance(node.get("blocks"), list):
                for item in node["blocks"]:
                    walk(item)
                return
            if isinstance(node.get("content"), list):
                for item in node["content"]:
                    walk(item)
                return
            if isinstance(node.get("content"), str):
                if node["content"]:
                    blocks.append(node["content"])
                return
            if isinstance(node.get("text"), str):
                if node["text"]:
                    blocks.append(node["text"])
                return
            for key, value in node.items():
                if key in _IGNORED_SECTION_KEYS:
                    continue
                if key in {"rows", "items", "children"} or isinstance(value, (Mapping, list, str)):
                    walk(value)
            return
        if isinstance(node, (list, tuple)):
            for item in node:
                walk(item)

    walk(section_node)
    return "\n".join(blocks)


def structural_errors(ctx: ParseContext) -> list[str]:
    """结构问题清单，空列表表示可以进评阅。

    只查三件事，每件都会真的让下游算不下去：正文不是对象、章节容器形状不对、
    必填章节缺席。章节里的内容对不对、够不够，是评分（#12/#13）与格式检查（#24）的事。
    """
    errors: list[str] = []
    content: object = ctx.content
    if not isinstance(content, dict):
        return ["正文不是 JSON 对象"]

    raw_sections = content.get(SECTIONS_KEY, {})
    entries: dict[str, object]
    if isinstance(raw_sections, Mapping):
        entries = {str(key): value for key, value in raw_sections.items()}
    elif isinstance(raw_sections, list):
        # 编辑器也可以把章节排成数组；只认带 key 的对象元素，其余按结构问题处理。
        entries = {}
        for item in raw_sections:
            if not isinstance(item, Mapping) or "key" not in item:
                errors.append("章节数组的元素必须是带 key 的对象")
                break
            entries[str(item["key"])] = item
    else:
        errors.append(f"{SECTIONS_KEY} 既不是对象也不是数组")
        entries = {}

    for key in entries:
        if not key or len(key) > MAX_SECTION_KEY_LENGTH:
            errors.append(f"章节键长度非法：{key[:16]}…")

    present = set(entries)
    missing = [spec.key for spec in ctx.sections if spec.required and spec.key not in present]
    if missing:
        errors.append(f"必填章节缺席：{', '.join(missing)}")
    return errors


@register(ReportSource.ONLINE)
def validate_online(ctx: ParseContext) -> ParseOutcome:
    """在线报告的内置校验器：结构对了就放行，没有可解析的二进制这回事。"""
    errors = structural_errors(ctx)
    if errors:
        return ParseOutcome.failed(ParseFailure.INVALID_CONTENT, "；".join(errors))
    return ParseOutcome(ok=True)
