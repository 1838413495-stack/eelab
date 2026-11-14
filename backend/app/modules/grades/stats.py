"""成绩统计的纯函数与口径定义（issue #17）。

验收要点"统计口径明确可复核"要求所有聚合只在这一处实现、且能被一组已知输入钉死——
这里不碰数据库、不碰 HTTP，#16/#25/#30 与导出文件读到的都是这里的输出。

口径（同时写进 docs/api-contract-draft.md 第 10 节，改动必须两处一起改）：

- **总体**：每份报告取当前生效发布批次（``PUBLISHED``，同报告多批次时取最新一次发布）
  的快照行。草稿批次与已撤回批次不计入。
- **比例**：所有跨量规版本的比较一律用 ``score / 满分``（总分对 ``rubric_versions.total_score``
  归一，维度分对维度 ``max_score`` 归一，缺省满分按权重推导 = 总分 × weight/100）。
- **均值/标准差**：算术平均；标准差是**总体标准差**（一个班就是总体，不是抽样）。
- **中位数与四分位**：``statistics.quantiles(method="inclusive")`` 的第 2/1/3 分位。
- **及格**：``ratio >= pass_ratio``（默认 0.6，查询可覆写并原样回显，复核时先看口径再看数）。
- **分档**：固定 10 档 0–100，**含下不含上**，100% 落最后一档。
- **数值出口**：统计量四舍五入到 4 位小数输出 float（图表用）；逐生分数保持两位小数原值。
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from statistics import mean, pstdev, quantiles

RATIO_PLACES = Decimal("0.0001")
DEFAULT_PASS_RATIO = Decimal("0.6")
BINS = 10

#: 随响应回显的口径说明；前端展示"这个数怎么算的"时直接引用，不再各自转述。
DEFINITIONS: dict[str, str] = {
    "population": "每份报告取生效发布批次（PUBLISHED，重发取最新发布）的快照；撤回批次与草稿不计",
    "ratio": (
        "比例 = 得分 / 满分；总分满分取量规版本 total_score，维度满分取 max_score（缺省按权重推导）"
    ),
    "stddev": "总体标准差（pstdev），一个班视为全量总体",
    "median_quartiles": "statistics.quantiles(method='inclusive') 的第 2/1/3 分位",
    "pass": "ratio >= pass_ratio（默认 0.60，可查询覆写并在 definitions 中回显）",
    "bins": "固定 10 档（步长 10%），含下不含上，100% 落入最后一档",
    "dimension_grouping": (
        "维度统计按（量规版本, 维度）分组，跨版本不合并——维度 key 同名不同义时不误导"
    ),
}


@dataclass(frozen=True, slots=True)
class ScoreSample:
    """一个统计个体的归一化输入。``score`` 是发布快照里的两位小数原值。"""

    report_id: int
    student_id: int
    score: Decimal
    total_possible: Decimal


@dataclass(frozen=True, slots=True)
class ScoreStats:
    count: int
    mean: float | None
    median: float | None
    std_dev: float | None
    min_score: float | None
    max_score: float | None
    q1: float | None
    q3: float | None
    pass_count: int
    pass_rate: float | None


@dataclass(frozen=True, slots=True)
class DistributionBin:
    lower_percent: int
    upper_percent: int
    count: int


@dataclass(frozen=True, slots=True)
class DimensionSample:
    report_id: int
    score: Decimal
    max_score: Decimal
    is_overridden: bool


@dataclass(frozen=True, slots=True)
class DimensionStat:
    rubric_version_id: int
    rubric_version_number: int
    dimension_id: int
    dimension_key: str
    dimension_name: str
    weight_percent: Decimal
    count: int
    mean_ratio: float | None
    low_share: float | None
    override_share: float | None


def _ratio(sample_score: Decimal, possible: Decimal) -> Decimal | None:
    if possible <= 0:
        return None
    return (sample_score / possible).quantize(RATIO_PLACES, rounding=ROUND_HALF_UP)


def _f(value: Decimal | float | None) -> float | None:
    if value is None:
        return None
    return float(Decimal(str(value)).quantize(RATIO_PLACES, rounding=ROUND_HALF_UP))


def score_stats(samples: list[ScoreSample], *, pass_ratio: Decimal) -> ScoreStats:
    """总分统计。空总体返回全 None + count=0，不抛异常——"没人发布"是合法状态。"""
    ratios = [r for r in (_ratio(s.score, s.total_possible) for s in samples) if r is not None]
    if not ratios:
        return ScoreStats(0, None, None, None, None, None, None, None, 0, None)
    ordered = sorted(ratios)
    pass_count = sum(1 for ratio in ratios if ratio >= pass_ratio)
    # 只有一个个体时，中位数与四分位就是它自己：``quantiles`` 要求至少两点，
    # 而"这个班只发布了一份成绩"是合法现场，不该变成 500。
    if len(ordered) == 1:
        median = q1 = q3 = ordered[0]
    else:
        median = quantiles(ordered, n=2, method="inclusive")[0]
        q1, _, q3 = quantiles(ordered, n=4, method="inclusive")
    return ScoreStats(
        count=len(ratios),
        mean=_f(mean(ordered)),
        median=_f(median),
        std_dev=_f(pstdev(ordered)),
        min_score=_f(ordered[0]),
        max_score=_f(ordered[-1]),
        q1=_f(q1),
        q3=_f(q3),
        pass_count=pass_count,
        pass_rate=_f(Decimal(pass_count) / Decimal(len(ratios))),
    )


def score_distribution(samples: list[ScoreSample]) -> list[DistributionBin]:
    """固定 10 档的占比直方。无样本时全 0 档照发——图表拿到的横轴永远是完整的。"""
    bins = [0] * BINS
    for sample in samples:
        ratio = _ratio(sample.score, sample.total_possible)
        if ratio is None:
            continue
        index = min(int(ratio * BINS), BINS - 1)
        bins[index] += 1
    return [
        DistributionBin(
            lower_percent=index * (100 // BINS),
            upper_percent=(index + 1) * (100 // BINS),
            count=count,
        )
        for index, count in enumerate(bins)
    ]


def dimension_stats(
    groups: list[tuple[tuple[int, int, str, str, Decimal], list[DimensionSample]]],
    *,
    low_ratio: Decimal,
) -> list[DimensionStat]:
    """按（量规版本, 维度）聚合。

    ``groups`` 的键元组：(version_id, dimension_id, key, name, weight)。

    ``low_share``：得分比例 < low_ratio（及格线）的份额——"共性弱项"的第一信号；
    ``override_share``：教师改分率——AI 建议与该维度判准的偏差信号，供 #15/#16 回看。
    """
    stats: list[DimensionStat] = []
    for (version_id, dimension_id, key, name, weight), items in groups:
        ratios = [r for r in (_ratio(i.score, i.max_score) for i in items) if r is not None]
        if not ratios:
            continue
        stats.append(
            DimensionStat(
                rubric_version_id=version_id,
                rubric_version_number=0,  # 由调用方按版本行回填；纯函数不查库
                dimension_id=dimension_id,
                dimension_key=key,
                dimension_name=name,
                weight_percent=weight,
                count=len(ratios),
                mean_ratio=_f(mean(ratios)),
                low_share=_f(
                    Decimal(sum(1 for ratio in ratios if ratio < low_ratio)) / Decimal(len(ratios))
                ),
                override_share=_f(
                    Decimal(sum(1 for item in items if item.is_overridden)) / Decimal(len(items))
                ),
            )
        )
    return stats
