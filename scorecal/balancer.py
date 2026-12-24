from __future__ import annotations

import math
from dataclasses import replace
from statistics import fmean, median, pstdev, stdev
from typing import Sequence

from .i18n import UserFacingError, msg
from .models import (
    CalibrationResult,
    ContestantScore,
    JudgeCalibration,
)


class CalibrationError(UserFacingError):
    """The matrix is not suitable for calibration."""


MAD_CONSISTENCY = 1.4826
IQR_CONSISTENCY = 1.349
MEAN_AD_CONSISTENCY = 1.2533141373


def _quantile(sorted_values: Sequence[float], q: float) -> float:
    """Linear-interpolation quantile (the common Type 7 definition)."""
    if not sorted_values:
        raise ValueError("empty sequence")
    if len(sorted_values) == 1:
        return float(sorted_values[0])
    pos = (len(sorted_values) - 1) * q
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return float(sorted_values[lo])
    frac = pos - lo
    return float(sorted_values[lo] * (1.0 - frac) + sorted_values[hi] * frac)


def robust_location_scale(values: Sequence[float]) -> tuple[float, float, str]:
    """Estimate a judge's centre and spread robustly.

    Center is always the median. Scale starts with the normal-consistent MAD,
    falling back to IQR, mean absolute deviation, then ordinary standard
    deviation only when the earlier estimators are degenerate (often because
    of many tied integer scores). A zero final scale means every score is
    identical and the judge carries no differentiation information.
    """
    vals = [float(v) for v in values]
    if not vals:
        raise CalibrationError(msg("error.calibration_no_scores"))
    center = float(median(vals))
    abs_dev = [abs(v - center) for v in vals]

    mad = float(median(abs_dev))
    if mad > 0:
        return center, MAD_CONSISTENCY * mad, "MAD"

    sorted_vals = sorted(vals)
    iqr = _quantile(sorted_vals, 0.75) - _quantile(sorted_vals, 0.25)
    if iqr > 0:
        return center, iqr / IQR_CONSISTENCY, "IQR"

    mean_ad = fmean(abs_dev)
    if mean_ad > 0:
        return center, mean_ad * MEAN_AD_CONSISTENCY, "平均绝对偏差"

    sd = float(stdev(vals)) if len(vals) > 1 else 0.0
    if sd > 0:
        return center, sd, "标准差"

    return center, 0.0, "无区分度"


def _close(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-12)


def calibrate(
    contestants: Sequence[str],
    judges: Sequence[str],
    scores: Sequence[Sequence[float | None]],
) -> CalibrationResult:
    """Robustly standardize each judge, average equally, map to raw-like scale.

    1. For judge j: centre c_j = median, scale s_j from MAD with fallbacks.
    2. z_ij = (x_ij - c_j) / s_j (zero for a judge with no differentiation).
    3. b_i = equal-weight mean over judges of z_ij.
    4. y_i = M + S * (b_i - mean(b)) / population_sd(b), where
       M is the raw grand mean and S is the mean non-zero robust scale.

    y_i therefore has mean M and population standard deviation S. No score is
    clipped, dropped, or given an extra weight.
    """
    n_contestants = len(contestants)
    n_judges = len(judges)
    if n_contestants < 2:
        raise CalibrationError(msg("error.calibration_two_contestants"))
    if n_judges < 2:
        raise CalibrationError(msg("error.calibration_two_judges"))
    if len(scores) != n_contestants:
        raise CalibrationError(msg("error.calibration_row_mismatch"))
    if any(len(row) != n_judges for row in scores):
        raise CalibrationError(msg("error.calibration_col_mismatch"))
    missing = [
        (i, j)
        for i, row in enumerate(scores)
        for j, value in enumerate(row)
        if value is None
    ]
    if missing:
        raise CalibrationError(
            msg("error.calibration_missing_unresolved", count=len(missing))
        )

    values_by_judge: list[list[float]] = []
    for j in range(n_judges):
        values = [float(scores[i][j]) for i in range(n_contestants)]  # type: ignore[arg-type]
        if any(not math.isfinite(v) for v in values):
            raise CalibrationError(msg("error.calibration_nonfinite"))
        values_by_judge.append(values)

    raw_values = [v for col in values_by_judge for v in col]
    raw_grand_mean = float(fmean(raw_values))

    centers: list[float] = []
    scales: list[float] = []
    methods: list[str] = []
    judges_out: list[JudgeCalibration] = []
    warnings: list[str] = []
    for j, values in enumerate(values_by_judge):
        center, scale, method = robust_location_scale(values)
        centers.append(center)
        scales.append(scale)
        methods.append(method)
        raw_mean_j = float(fmean(values))
        raw_sd_j = float(stdev(values)) if len(values) > 1 else 0.0
        flags: list[str] = []
        if method != "MAD":
            if scale == 0:
                flags.append("所有评分相同，无区分信息")
            else:
                flags.append(f"MAD 为 0，改用{method}估计尺度")
        judges_out.append(
            JudgeCalibration(
                judge=judges[j],
                n=len(values),
                raw_mean=raw_mean_j,
                median=center,
                raw_sd=raw_sd_j,
                robust_scale=scale,
                scale_method=method,
                min_score=min(values),
                max_score=max(values),
                flags=flags,
            )
        )

    positive_scales = [s for s in scales if s > 0]
    target_scale = float(fmean(positive_scales)) if positive_scales else 0.0

    # Relative descriptive comments help users audit the effect, but they do
    # not alter any weight or remove a judge.
    if positive_scales:
        typical_scale = float(median(positive_scales))
        typical_center = float(median(centers))
        for j, judge_info in enumerate(judges_out):
            if judge_info.robust_scale <= 0:
                continue
            if typical_scale > 0:
                ratio = judge_info.robust_scale / typical_scale
                if ratio >= 2.5:
                    judge_info.flags.append(f"评分尺度约为评委中位数的 {ratio:.1f} 倍")
                elif ratio <= 0.4:
                    judge_info.flags.append(f"评分尺度约为评委中位数的 {ratio:.1f} 倍")
            # How far this judge's typical score sits from the judges' typical
            # median, in units of the typical within-judge spread.
            if typical_scale > 0:
                shift = (judge_info.median - typical_center) / typical_scale
                if abs(shift) >= 2.0:
                    direction = "偏高" if shift > 0 else "偏低"
                    judge_info.flags.append(f"给分中心明显{direction}")

    composites: list[float] = []
    for i in range(n_contestants):
        total = 0.0
        for j in range(n_judges):
            if scales[j] > 0:
                total += (float(scores[i][j]) - centers[j]) / scales[j]
            # A judge with a zero scale contributes zero for everyone. The
            # judge remains in the equal-weight mean, which rescales uniformly.
        composites.append(total / n_judges)

    mean_composite = float(fmean(composites))
    sd_composite = float(pstdev(composites))
    zero_spread = sd_composite <= 1e-12 or target_scale <= 0
    if zero_spread:
        balanced = [raw_grand_mean] * n_contestants
        warnings.append("所有选手均衡后没有可区分的分差，均衡分统一记为原表平均分。")
    else:
        balanced = [
            raw_grand_mean
            + target_scale * (composite - mean_composite) / sd_composite
            for composite in composites
        ]

    # Rank on the unrounded calibration composite, using competition ranking
    # (1, 2, 2, 4). Stable original order breaks only the display order.
    order = sorted(range(n_contestants), key=lambda i: (-composites[i], i))
    ranks = [0] * n_contestants
    current_rank = 0
    previous_composite: float | None = None
    for position, idx in enumerate(order):
        if previous_composite is None or not _close(composites[idx], previous_composite):
            current_rank = position + 1
        ranks[idx] = current_rank
        previous_composite = composites[idx]

    raw_means = [
        float(fmean([values_by_judge[j][i] for j in range(n_judges)]))
        for i in range(n_contestants)
    ]

    contestants_out = [
        ContestantScore(
            name=contestants[i],
            original_index=i,
            rank=ranks[i],
            balanced=balanced[i],
            raw_mean=raw_means[i],
            composite=composites[i],
            judge_count=n_judges,
        )
        for i in range(n_contestants)
    ]
    contestants_out.sort(key=lambda item: (item.rank, item.original_index))

    for info in judges_out:
        if info.robust_scale == 0:
            warnings.append(
                f"评委「{info.judge}」的所有评分相同，不能区分选手；已保留其数据，标准分记 0。"
            )
        elif info.scale_method != "MAD":
            warnings.append(
                f"评委「{info.judge}」的 MAD 为 0，已改用{info.scale_method}估计分差尺度。"
            )
    if n_judges == 2:
        warnings.append("只有 2 位评委，稳健尺度估计较不稳定，结果仅供谨慎参考。")
    if n_contestants < 3:
        warnings.append("选手人数少于 3 人，分差尺度估计很有限，结果仅供谨慎参考。")
    if not zero_spread:
        lo = min(raw_values)
        hi = max(raw_values)
        outside = [
            item.name
            for item in contestants_out
            if item.balanced < lo - 1e-9 or item.balanced > hi + 1e-9
        ]
        if outside:
            warnings.append(
                "线性映射后均衡分超出原始评分最小值–最大值范围："
                + "、".join(outside[:8])
                + (" 等" if len(outside) > 8 else "")
                + "；未作截断，以免改变名次。"
            )

    return CalibrationResult(
        contestants=contestants_out,
        judges=judges_out,
        target_mean=raw_grand_mean,
        target_sd=target_scale,
        composite_sd=sd_composite,
        raw_mean=raw_grand_mean,
        warnings=warnings,
    )


def _plain_number(value: float) -> str:
    """Display a boundary number without a trailing .0."""
    return f"{value:g}"


def validate_score_bounds(
    scores: Sequence[Sequence[float | None]],
    lower: float,
    upper: float,
) -> None:
    """Reject boundaries that do not contain every participating raw score.

    Requiring the raw scores to be inside the range also guarantees that the
    raw grand mean used as the compression centre is inside the range.
    """
    if not (math.isfinite(lower) and math.isfinite(upper)) or lower >= upper:
        raise CalibrationError(msg("error.bounds_order"))
    values = [
        float(value)
        for row in scores
        for value in row
        if value is not None and math.isfinite(float(value))
    ]
    if not values:
        raise CalibrationError(msg("error.calibration_no_scores"))
    actual_min = min(values)
    actual_max = max(values)
    if actual_min < lower:
        raise CalibrationError(
            msg("error.bounds_below_raw", actual=_plain_number(actual_min))
        )
    if actual_max > upper:
        raise CalibrationError(
            msg("error.bounds_above_raw", actual=_plain_number(actual_max))
        )


def apply_score_bounds(
    result: CalibrationResult,
    lower: float,
    upper: float,
) -> CalibrationResult:
    """Order-preserving bound: only shrink around the raw grand mean if needed.

    If every balanced score already lies in [lower, upper], scores are left
    untouched. Otherwise all balanced scores are multiplied, as deviations
    from the original raw grand mean M, by the largest factor k <= 1 that
    brings both tails inside the range. This keeps the average equal to M,
    preserves order (no new ties), and never clips individual scores.
    """
    if not (math.isfinite(lower) and math.isfinite(upper)) or lower >= upper:
        raise CalibrationError(msg("error.bounds_order"))
    values = [item.balanced for item in result.contestants]
    if not values:
        return replace(result, score_lower=lower, score_upper=upper)
    max_y = max(values)
    min_y = min(values)
    center = result.raw_mean
    if center < lower - 1e-12 or center > upper + 1e-12:
        raise CalibrationError(msg("error.bounds_center_outside"))

    factor = 1.0
    if max_y > upper:
        span = max_y - center
        if span > 0:
            factor = min(factor, (upper - center) / span)
    if min_y < lower:
        span = center - min_y
        if span > 0:
            factor = min(factor, (center - lower) / span)

    factor = max(0.0, min(1.0, factor))
    if factor >= 1.0 - 1e-15:
        return replace(result, score_lower=lower, score_upper=upper, compressed=False)

    adjusted = [
        replace(item, balanced=center + factor * (item.balanced - center))
        for item in result.contestants
    ]
    warnings = list(result.warnings)
    warnings.append(
        f"均衡分越界，已围绕原表平均分按 {factor:.4f} 倍等比压缩至 "
        f"[{_plain_number(lower)}, {_plain_number(upper)}]。"
    )
    return replace(
        result,
        contestants=adjusted,
        warnings=warnings,
        score_lower=lower,
        score_upper=upper,
        compressed=True,
    )


def remove_and_calibrate(
    contestants: Sequence[str],
    judges: Sequence[str],
    scores: Sequence[Sequence[float | None]],
    exclude_contestants: set[int] | None = None,
    exclude_judges: set[int] | None = None,
) -> CalibrationResult:
    """Convenience wrapper used by the UI after resolving missing cells."""
    exclude_contestants = exclude_contestants or set()
    exclude_judges = exclude_judges or set()
    keep_c = [i for i in range(len(contestants)) if i not in exclude_contestants]
    keep_j = [j for j in range(len(judges)) if j not in exclude_judges]
    sub_scores = [[scores[i][j] for j in keep_j] for i in keep_c]
    return calibrate(
        [contestants[i] for i in keep_c],
        [judges[j] for j in keep_j],
        sub_scores,
    )
