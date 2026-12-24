from __future__ import annotations

import math

import pytest

from scorecal.balancer import (
    CalibrationError,
    apply_score_bounds,
    calibrate,
    remove_and_calibrate,
    robust_location_scale,
    validate_score_bounds,
)


def test_robust_scale_fallbacks() -> None:
    # Ordinary MAD path.
    center, scale, method = robust_location_scale([1, 2, 3, 4, 100])
    assert center == 3
    assert method == "MAD"
    assert scale == pytest.approx(1.4826)

    # MAD is zero (more than half tied), IQR still shows spread.
    center, scale, method = robust_location_scale([80, 80, 80, 85, 90])
    assert center == 80
    assert method == "IQR"
    assert scale == pytest.approx(5 / 1.349)

    # MAD and IQR are zero, mean absolute deviation remains positive.
    center, scale, method = robust_location_scale([80, 80, 80, 80, 100])
    assert center == 80
    assert method == "平均绝对偏差"
    assert scale == pytest.approx(4.0 * 1.2533141373)

    # Every score is the same: no differentiation information.
    assert robust_location_scale([88, 88, 88]) == (88.0, 0.0, "无区分度")


def test_equal_weights_and_known_result() -> None:
    contestants = ["甲", "乙", "丙", "丁"]
    judges = ["A", "B", "C"]
    scores = [
        [95, 60, 80],
        [90, 72, 79],
        [85, 78, 78],
        [80, 96, 77],
    ]
    result = calibrate(contestants, judges, scores)
    assert result.target_mean == pytest.approx(sum(map(sum, scores)) / 12)
    nonzero = [j.robust_scale for j in result.judges if j.robust_scale > 0]
    assert len(nonzero) == 3
    assert result.target_sd == pytest.approx(sum(nonzero) / 3)

    # Final values are on the raw-like scale and have mean M and population SD S.
    balanced = [c.balanced for c in result.contestants]
    assert sum(balanced) / len(balanced) == pytest.approx(result.target_mean)
    pop_sd = math.sqrt(sum((v - result.target_mean) ** 2 for v in balanced) / len(balanced))
    assert pop_sd == pytest.approx(result.target_sd, rel=1e-10)

    # The most consistent competitor across differently harsh/wide judges wins.
    by_name = {c.name: c for c in result.contestants}
    assert by_name["甲"].rank == 1
    assert by_name["乙"].rank == 2
    assert by_name["丙"].rank == 3
    assert by_name["丁"].rank == 3
    assert [c.rank for c in result.contestants] == sorted(c.rank for c in result.contestants)

    # z-scores use median and MAD; all three judges enter with equal weight.
    by_judge = {j.judge: j for j in result.judges}
    z_a_first = (95 - by_judge["A"].median) / by_judge["A"].robust_scale
    z_b_first = (60 - by_judge["B"].median) / by_judge["B"].robust_scale
    z_c_first = (80 - by_judge["C"].median) / by_judge["C"].robust_scale
    expected_composite = (z_a_first + z_b_first + z_c_first) / 3
    assert by_name["甲"].composite == pytest.approx(expected_composite)


def test_adding_a_constant_to_one_judge_preserves_gaps() -> None:
    contestants = ["甲", "乙", "丙", "丁", "戊"]
    judges = ["A", "B", "C"]
    base = [
        [90, 60, 75],
        [85, 65, 74],
        [80, 70, 73],
        [75, 80, 72],
        [70, 95, 71],
    ]
    shifted = [[row[0] + 200, row[1], row[2]] for row in base]
    r1 = calibrate(contestants, judges, base)
    r2 = calibrate(contestants, judges, shifted)
    b1 = {c.name: c.balanced for c in r1.contestants}
    b2 = {c.name: c.balanced for c in r2.contestants}
    # Only the target mean shifts (by 200/3); all gaps and ranks are unchanged.
    for name in contestants:
        assert b2[name] - b1[name] == pytest.approx(200 / 3)
    assert [(c.name, c.rank) for c in r1.contestants] == [
        (c.name, c.rank) for c in r2.contestants
    ]


def test_no_clipping_even_outside_raw_range() -> None:
    contestants = ["A", "B", "C", "D", "E", "F"]
    judges = ["J1", "J2", "J3"]
    scores = [
        [100, 100, 100],
        [95, 98, 96],
        [90, 92, 91],
        [85, 86, 88],
        [80, 81, 79],
        [70, 60, 65],
    ]
    result = calibrate(contestants, judges, scores)
    top = max(c.balanced for c in result.contestants)
    bottom = min(c.balanced for c in result.contestants)
    assert top > 100 or bottom < 60
    assert any("超出原始评分" in w for w in result.warnings)
    # No clipping means the extreme competitor keeps their full linear gap.
    order = sorted(result.contestants, key=lambda c: c.rank)
    assert order[0].name == "A"
    assert order[-1].name == "F"


def test_ties_use_competition_ranking() -> None:
    contestants = ["甲", "乙", "丙", "丁", "戊"]
    judges = ["A", "B", "C"]
    # 甲 and 丁 have identical score profiles and must tie.
    scores = [
        [88, 90, 85],
        [80, 82, 79],
        [70, 75, 72],
        [88, 90, 85],
        [95, 93, 96],
    ]
    result = calibrate(contestants, judges, scores)
    by_name = {c.name: c for c in result.contestants}
    assert by_name["甲"].rank == by_name["丁"].rank
    assert by_name["戊"].rank == 1
    assert by_name["甲"].rank == 2
    assert by_name["乙"].rank == 4  # skips rank 3 after the tie
    # 丙 is last; competition ranking skips after the tie.
    assert by_name["丙"].rank == 5


def test_zero_variance_judge_is_kept_and_flagged() -> None:
    contestants = ["A", "B", "C", "D"]
    judges = ["J1", "J2", "Flat"]
    scores = [
        [90, 70, 80],
        [85, 75, 80],
        [80, 85, 80],
        [75, 95, 80],
    ]
    result = calibrate(contestants, judges, scores)
    flat = next(j for j in result.judges if j.judge == "Flat")
    assert flat.robust_scale == 0
    assert flat.scale_method == "无区分度"
    assert flat.flags
    assert any("Flat" in w and "所有评分相同" in w for w in result.warnings)
    # Finite, non-degenerate output; this judge contributes equally zero z-scores.
    assert all(math.isfinite(c.balanced) for c in result.contestants)
    assert len({round(c.balanced, 8) for c in result.contestants}) > 1


def test_all_equal_scores_produce_a_tie_not_a_crash() -> None:
    result = calibrate(["A", "B", "C"], ["J1", "J2"], [[80, 90], [80, 90], [80, 90]])
    assert all(c.balanced == pytest.approx(85) for c in result.contestants)
    assert all(c.rank == 1 for c in result.contestants)
    assert any("没有可区分的分差" in w for w in result.warnings)


def test_requires_complete_matrix_and_minimum_sizes() -> None:
    with pytest.raises(CalibrationError):
        calibrate(["A", "B"], ["J1", "J2"], [[80, 90], [85, None]])
    with pytest.raises(CalibrationError):
        calibrate(["A"], ["J1", "J2"], [[80, 90]])
    with pytest.raises(CalibrationError):
        calibrate(["A", "B"], ["J1"], [[80], [90]])


def test_remove_and_calibrate() -> None:
    result = remove_and_calibrate(
        ["A", "B", "C"], ["J1", "J2", "J3"], [[80, 90, 70], [85, 95, 75], [90, 100, 80]],
        exclude_contestants={2}, exclude_judges={2},
    )
    assert {c.name for c in result.contestants} == {"A", "B"}
    assert len(result.judges) == 2
    assert any("只有 2 位评委" in w for w in result.warnings)


def test_validate_score_bounds_rejects_bad_ranges() -> None:
    scores = [[60, 70], [80, 90]]
    validate_score_bounds(scores, 0, 100)
    with pytest.raises(CalibrationError) as exc_info:
        validate_score_bounds(scores, 70, 100)
    assert exc_info.value.message.key == "error.bounds_below_raw"
    assert exc_info.value.message.params["actual"] == "60"
    with pytest.raises(CalibrationError) as exc_info:
        validate_score_bounds(scores, 0, 85)
    assert exc_info.value.message.key == "error.bounds_above_raw"
    with pytest.raises(CalibrationError) as exc_info:
        validate_score_bounds(scores, 100, 0)
    assert exc_info.value.message.key == "error.bounds_order"


def test_order_preserving_compression_only_when_out_of_bounds() -> None:
    contestants = ["A", "B", "C", "D", "E", "F"]
    judges = ["J1", "J2", "J3"]
    scores = [
        [100, 100, 100],
        [95, 98, 96],
        [90, 92, 91],
        [85, 86, 88],
        [80, 81, 79],
        [70, 60, 65],
    ]
    result = calibrate(contestants, judges, scores)
    assert max(c.balanced for c in result.contestants) > 100

    # Already inside the range: untouched, no compression flag.
    untouched = apply_score_bounds(result, 0, 200)
    assert untouched.compressed is False
    assert [c.balanced for c in untouched.contestants] == [
        c.balanced for c in result.contestants
    ]

    bounded = apply_score_bounds(result, 0, 100)
    assert bounded.compressed is True
    values = [c.balanced for c in bounded.contestants]
    assert max(values) == pytest.approx(100)
    assert min(values) >= 0
    assert sum(values) / len(values) == pytest.approx(result.raw_mean)
    # Scaling around the mean preserves the full order and avoids new ties.
    assert [c.name for c in bounded.contestants] == [c.name for c in result.contestants]
    assert [c.rank for c in bounded.contestants] == [c.rank for c in result.contestants]
    assert len({round(v, 12) for v in values}) == len({round(c.balanced, 12) for c in result.contestants})

    with pytest.raises(CalibrationError) as exc_info:
        apply_score_bounds(result, 90, 100)
    assert exc_info.value.message.key == "error.bounds_center_outside"
