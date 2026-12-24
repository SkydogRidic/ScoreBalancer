# Scoring algorithm

**English | [简体中文](ALGORITHM.zh-CN.md)**

This document describes the scoring method used by Score Balancer. The implementation is in [`scorecal/balancer.py`](../scorecal/balancer.py); the range check and end-to-end orchestration are in [`scorecal/service.py`](../scorecal/service.py).

## 1. What problem does it solve?

Suppose several judges score the same contestants. Two things make raw totals unfair:

1. **Location / leniency differences.** One judge tends to give everyone higher scores than another.
2. **Scale / spread differences.** One judge uses a wide range (for example 60–100), while another gives almost everyone 80–85.

Adding raw scores gives more influence to the first kind of judge: a lenient judge with a wide scale can dominate the result. Score Balancer first converts every judge's ratings to **standard scores relative to that judge's own ratings**, then combines the judges equally, and finally maps the result back to a readable scale.

The method assumes every participating judge scored every participating contestant. It is not an equating method for incomplete judge panels.

## 2. Notation

- *i* runs over contestants, *j* over judges.
- *xᵢⱼ* is the raw score given by judge *j* to contestant *i*.
- *J* is the number of participating judges and *N* the number of contestants.
- All scores used below are the **participating raw scores** after any user-confirmed exclusion of a whole contestant or whole judge.

## 3. Step 1 — each judge gets their own ruler

### 3.1 Robust centre

For judge *j*,

```text
cⱼ = median(x₁ⱼ, x₂ⱼ, …, x_Nj)
```

The median is the middle value after sorting. It is not pulled far by one unusually high or low score.

### 3.2 Robust scale

For each score, take its distance from the judge's median:

```text
dᵢⱼ = |xᵢⱼ − cⱼ|
MADⱼ = median(d₁ⱼ, d₂ⱼ, …, d_Nj)
```

When the MAD is positive, use

```text
sⱼ = 1.4826 × MADⱼ
```

The constant 1.4826 makes MAD comparable in magnitude to an ordinary standard deviation under a normal distribution. It does not change the ordering of the judge's scores.

If the MAD is zero, fall back in this order, stopping at the first positive value:

1. `IQR / 1.349`, where IQR = Q3 − Q1 (linear-interpolation quartiles);
2. `mean(|x − cⱼ|) × 1.2533`;
3. sample standard deviation.

If every fallback is still zero, every score from that judge is identical. The judge cannot distinguish contestants; their standard score contribution is set to 0 and a note is written to the local log. The judge is not removed and no raw score is deleted.

The centre is always the median, even if the scale has to use a fallback.

## 4. Step 2 — standardize inside each judge

```text
zᵢⱼ = (xᵢⱼ − cⱼ) / sⱼ       when sⱼ > 0
zᵢⱼ = 0                       when sⱼ = 0
```

- Subtracting *cⱼ* removes the judge's overall generosity or strictness.
- Dividing by *sⱼ* puts judges with different spreads on a common footing.
- *zᵢⱼ* = 0 is the judge's own typical middle; +1 is one typical judge spread above it.

## 5. Step 3 — equal-weight composite

```text
bᵢ = (zᵢ₁ + zᵢ₂ + … + zᵢJ) / J
```

Every judge has exactly one vote after standardization. No judge receives an extra weight, and no individual score is clipped or dropped. A judge with zero scale contributes zero for every contestant; this shifts/scales the composite uniformly and does not affect the ranking.

## 6. Step 4 — map back to a readable score

Let:

- *M* = arithmetic mean of all participating raw scores;
- *S* = arithmetic mean of the positive robust scales *sⱼ* (zero-scale judges are excluded from this average only);
- *b̄* = mean of the composites *bᵢ*;
- `popSD(b)` = population standard deviation of the composites over the contestants (divide by *N*).

If `popSD(b) > 0` and *S* > 0:

```text
Yᵢ = M + S × (bᵢ − b̄) / popSD(b)
```

This is a linear map, so it preserves order. It puts the balanced scores back at the raw table's overall level with a typical judge-internal spread. As a result:

- the mean of *Y* is *M*;
- the population standard deviation of *Y* is *S*;
- a score gap is expressed in units of a typical judge's within-judge spread, rather than in arbitrary raw points.

If all composites are equal (or *S* = 0), every balanced score is set to *M* and everyone ties.

This mapping uses *M* (the raw grand mean), **not the median**, as its centre.

## 7. Step 5 — enforce the user's score range

The confirmation window asks for a minimum score and a full score. Defaults are 0 and 100; they reset for every new file.

### 7.1 Validation before calculation

The program requires:

1. both values are finite numbers;
2. minimum < full score;
3. every participating raw score lies in `[minimum, full score]`.

If any condition fails, no score is calculated or written. The window shows the conflict in the current interface language (for example, it reports the lowest/highest raw score when the entered range does not contain it). The program never silently changes the user's values.

Because every raw score is inside the range, *M* is guaranteed to be inside the range as well.

### 7.2 Order-preserving compression only when needed

First compute *Y* normally. If every *Yᵢ* is already in `[lower, upper]`, nothing changes.

Otherwise let *maxY* = max(*Y*), *minY* = min(*Y*), and compute *k* from the sides that actually exceed the range:

```text
k = 1
if maxY > upper:   k = min(k, (upper − M) / (maxY − M))
if minY < lower:   k = min(k, (M − lower) / (M − minY))
Yᵢ' = M + k × (Yᵢ − M)
```

Properties:

- **Guaranteed range:** all compressed scores lie in `[lower, upper]`.
- **No clipping:** an extreme contestant is not simply set to the boundary.
- **No new ties:** with *k* > 0 the transform is strictly increasing; identical profiles remain tied.
- **Ranking unchanged:** because the transform is monotone, ranks computed before compression stay valid.
- **Mean unchanged:** the centre is still *M*.
- **Cost:** the whole distribution becomes narrower when compression is triggered. Because *k* ≤ 1, scores are never expanded.

The validity of this centre depends on the validation above. Calling the low-level compression routine with a centre outside the range raises a calibration error instead of clipping.

## 8. Ranking, ties, and display

- Ranks are computed from the **unrounded** composite *b* (equivalent to ranking the linear map of *Y*).
- Ties are exact comparisons using a tiny floating-point tolerance. No name or raw-average tie-breaker is applied.
- Competition ranking is used: tied entries get the same rank and subsequent ranks skip, e.g. `1, 2, 2, 4`.
- Display and workbook cells are rounded half-up to two decimal places.
- The output also lists each contestant's raw arithmetic mean and the number of judges, for reference only; neither is used to rank.

## 9. Worked example

Five fictional contestants and three judges. The judges' medians are 82, 75, and 80; their robust scales are about 8.90, 14.83, and 2.97. Judge 1 is generous and fairly wide, Judge 3 gives narrow scores, and Judge 2 is strict with a wide range.

| Contestant | Judge 1 | Judge 2 | Judge 3 | Raw average |
| --- | ---: | ---: | ---: | ---: |
| A | 95 | 60 | 85 | 80.00 |
| B | 88 | 68 | 82 | 79.33 |
| C | 82 | 75 | 80 | 79.00 |
| D | 76 | 85 | 78 | 79.67 |
| E | 70 | 93 | 75 | 79.33 |

The raw averages are nearly identical. That does not mean the judges agree; the leniency and spread effects hide the disagreement.

The per-judge standard scores (rounded to two decimals) are:

| Contestant | Judge 1 z | Judge 2 z | Judge 3 z | Composite b (mean z) | Balanced score | Rank |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A | +1.46 | −1.01 | +1.69 | +0.71 | 92.91 | 1 |
| B | +0.67 | −0.47 | +0.67 | +0.29 | 84.58 | 2 |
| C | 0.00 | 0.00 | 0.00 | 0.00 | 78.78 | 3 |
| D | −0.67 | +0.67 | −0.67 | −0.22 | 74.32 | 4 |
| E | −1.35 | +1.21 | −1.69 | −0.61 | 66.74 | 5 |

Here *M* = 79.4667, *S* = 8.8956, and the composite mean is 0.0344 before centring.

Consider A: Judge 1 gave 95, which is +1.46 typical Judge 1 spreads; Judge 2 gave 60, which is −1.01 Judge 2 spreads; Judge 3 gave 85, which is +1.69 Judge 3 spreads. The average is +0.71. After linear mapping to the original-like level, A receives 92.91. A is far above the middle for two judges and only moderately below the middle for Judge 2, so A ranks first under equal judge weight.

## 10. What the method corrects and what it does not

**Corrects**

- judge-level location (systematic leniency or severity);
- judge-level spread (narrow vs wide scoring);
- the effect of one extreme score on the calibration *parameters*, because median/MAD are robust;
- out-of-range final scores, via bounded compression without clipping.

**Does not correct**

- a judge deliberately favouring a particular contestant or applying the wrong criteria;
- data-entry errors;
- non-interval scales where “one point” has no stable meaning even within a judge;
- incomplete panel designs where different contestants are scored by different sets of judges.

**Interpretation**

The output is a relative score for the judges and contestants in that run. It is not an absolute ability estimate and should not be compared across competitions without care. Standardization can amplify differences when a judge uses a very narrow range; the robust scale and zero-scale protections limit pathologies but cannot create information that is not present in the ratings.

## 11. Implementation notes

- Robust scale constants: `MAD_CONSISTENCY = 1.4826`, `IQR_CONSISTENCY = 1.349`, `MEAN_AD_CONSISTENCY = 1.2533141373`.
- The output averages are linear; all tie decisions use the unrounded values.
- Zero-scale judges are kept, contribute *z* = 0, and are excluded only from the target *S* average (they have no spread information).
- The score-range validation is applied to the final participating matrix after missing-score exclusions, inside `service.finalize`.
- The plain workbook is written by [`scorecal/report.py`](../scorecal/report.py); one worksheet only. No styling beyond font size and row/column spacing is applied.
