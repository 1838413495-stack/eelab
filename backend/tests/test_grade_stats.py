"""成绩统计口径的金标准用例（issue #17）。

这里的数字都是手算的，不是把实现的输出抄回来：``statistics`` 的 inclusive 分位、
总体标准差与"含下不含上"的分档一旦被人改成抽样口径或右闭区间，用例必须红。
"""

from __future__ import annotations

from decimal import Decimal

from app.modules.grades.stats import (
    BINS,
    DEFAULT_PASS_RATIO,
    DEFINITIONS,
    DimensionSample,
    ScoreSample,
    dimension_stats,
    score_distribution,
    score_stats,
)


def _samples(scores: list[str], possible: str = "100.00") -> list[ScoreSample]:
    return [
        ScoreSample(
            report_id=index, student_id=index, score=Decimal(s), total_possible=Decimal(possible)
        )
        for index, s in enumerate(scores, start=1)
    ]


EIGHT = ["20.00", "40.00", "50.00", "60.00", "70.00", "80.00", "90.00", "100.00"]


def test_score_stats_matches_hand_computed_values() -> None:
    """8 个已知得分率：均值 0.6375、中位 0.65、总体标准差 0.2497、Q1 0.475、Q3 0.825。"""
    stats = score_stats(_samples(EIGHT), pass_ratio=DEFAULT_PASS_RATIO)
    assert stats.count == 8
    assert stats.mean == 0.6375
    assert stats.median == 0.65
    assert stats.std_dev == 0.2497  # sqrt(0.49875 / 8)，总体口径而非样本口径
    assert stats.min_score == 0.2
    assert stats.max_score == 1.0
    assert stats.q1 == 0.475  # (n-1)*0.25 = 1.75 → 0.4 + 0.75*0.1
    assert stats.q3 == 0.825  # (n-1)*0.75 = 5.25 → 0.8 + 0.25*0.1
    assert stats.pass_count == 5  # 0.6 本身算及格
    assert stats.pass_rate == 0.625


def test_pass_ratio_is_inclusive_and_overridable() -> None:
    samples = _samples(["60.00", "59.99", "100.00"])
    assert score_stats(samples, pass_ratio=Decimal("0.6")).pass_count == 2
    assert score_stats(samples, pass_ratio=Decimal("0.61")).pass_count == 1
    assert score_stats(samples, pass_ratio=Decimal("0")).pass_count == 3
    assert score_stats(samples, pass_ratio=Decimal("1")).pass_count == 1


def test_single_sample_does_not_need_two_data_points() -> None:
    """一个班只发布了一份成绩也是合法现场：分位数就是它自己，标准差为 0。"""
    stats = score_stats(_samples(["83.50"]), pass_ratio=DEFAULT_PASS_RATIO)
    assert stats.count == 1
    assert stats.mean == stats.median == stats.q1 == stats.q3 == 0.835
    assert stats.std_dev == 0.0
    assert stats.pass_count == 1
    assert stats.pass_rate == 1.0


def test_empty_population_returns_nulls_not_an_error() -> None:
    stats = score_stats([], pass_ratio=DEFAULT_PASS_RATIO)
    assert stats.count == 0
    assert stats.pass_count == 0
    assert all(
        value is None
        for value in (
            stats.mean,
            stats.median,
            stats.std_dev,
            stats.min_score,
            stats.max_score,
            stats.q1,
            stats.q3,
            stats.pass_rate,
        )
    )
    assert [bucket.count for bucket in score_distribution([])] == [0] * BINS


def test_zero_max_score_is_not_a_division_by_zero() -> None:
    """满分缺失（0）的快照不参与统计，而不是把整次请求打成 500。"""
    samples = _samples(["80.00"], possible="0.00") + _samples(["50.00"])
    stats = score_stats(samples, pass_ratio=DEFAULT_PASS_RATIO)
    assert stats.count == 1
    assert stats.mean == 0.5
    counts = [bucket.count for bucket in score_distribution(samples)]
    assert counts == [0] * 5 + [1] + [0] * 4


def test_distribution_bins_are_left_inclusive_and_last_bin_takes_full_score() -> None:
    edges = ["0.00", "9.99", "10.00", "59.99", "60.00", "99.99", "100.00"]
    bins = score_distribution(_samples(edges))
    assert [(b.lower_percent, b.upper_percent) for b in bins] == [
        (index * 10, index * 10 + 10) for index in range(BINS)
    ]
    assert [b.count for b in bins] == [2, 1, 0, 0, 0, 1, 1, 0, 0, 2]
    assert sum(b.count for b in bins) == len(edges)


def test_ratios_normalise_across_rubric_totals() -> None:
    """跨量规版本比较只看比例：25/50 与 100/200 是同一个 0.5。"""
    mixed = _samples(["25.00"], possible="50.00") + _samples(["100.00"], possible="200.00")
    stats = score_stats(mixed, pass_ratio=DEFAULT_PASS_RATIO)
    assert stats.count == 2
    assert stats.mean == stats.min_score == stats.max_score == 0.5
    assert stats.std_dev == 0.0
    assert stats.pass_count == 0


def test_dimension_stats_groups_and_shares() -> None:
    key = (7, 3, "circuit", "电路搭建", Decimal("40.00"))
    items = [
        DimensionSample(
            report_id=1, score=Decimal("12.00"), max_score=Decimal("20.00"), is_overridden=True
        ),
        DimensionSample(
            report_id=2, score=Decimal("8.00"), max_score=Decimal("20.00"), is_overridden=False
        ),
        DimensionSample(
            report_id=3, score=Decimal("20.00"), max_score=Decimal("20.00"), is_overridden=False
        ),
        DimensionSample(
            report_id=4, score=Decimal("10.00"), max_score=Decimal("20.00"), is_overridden=True
        ),
    ]
    stats = dimension_stats([(key, items)], low_ratio=DEFAULT_PASS_RATIO)
    assert len(stats) == 1
    row = stats[0]
    assert row.rubric_version_id == 7 and row.dimension_id == 3
    assert row.dimension_key == "circuit" and row.dimension_name == "电路搭建"
    assert row.count == 4
    assert row.mean_ratio == 0.625  # (0.6 + 0.4 + 1.0 + 0.5) / 4
    assert row.low_share == 0.5  # 0.4 与 0.5 低于及格线
    assert row.override_share == 0.5
    assert row.weight_percent == Decimal("40.00")


def test_dimension_stats_keeps_versions_apart_and_skips_empty_groups() -> None:
    same_key_v1 = (1, 10, "result", "结果分析", Decimal("50.00"))
    same_key_v2 = (2, 20, "result", "结果分析", Decimal("50.00"))
    sample = DimensionSample(
        report_id=1, score=Decimal("10.00"), max_score=Decimal("20.00"), is_overridden=False
    )
    stats = dimension_stats(
        [(same_key_v1, [sample]), (same_key_v2, [sample]), ((3, 30, "x", "X", Decimal("1")), [])],
        low_ratio=DEFAULT_PASS_RATIO,
    )
    assert [(row.rubric_version_id, row.dimension_id) for row in stats] == [(1, 10), (2, 20)]
    assert all(row.mean_ratio == 0.5 for row in stats)


def test_definitions_cover_every_reported_statistic() -> None:
    """口径说明是响应的一部分：少一条就意味着前端要自己转述算法。"""
    assert set(DEFINITIONS) == {
        "population",
        "ratio",
        "stddev",
        "median_quartiles",
        "pass",
        "bins",
        "dimension_grouping",
    }
    assert all(text.strip() for text in DEFINITIONS.values())
    assert Decimal("0.6") == DEFAULT_PASS_RATIO
