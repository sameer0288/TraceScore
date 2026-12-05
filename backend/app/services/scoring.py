"""Deterministic scoring. The model only gives a 1-5 score per criterion; everything that
decides pass/fail happens here, in plain code that is unit tested and identical across models.

    percent(criterion) = (score - 1) * 25                     1 -> 0, 3 -> 50, 5 -> 100
    overall            = sum(weight * percent) / sum(weight)   rounded to 1 decimal
    passed             = overall >= overall_threshold
                         and every mandatory criterion >= its own threshold
                         and no policy violation was found
"""
from dataclasses import dataclass, field


def to_percent(score: int) -> float:
    if not 1 <= score <= 5:
        raise ValueError(f"score must be 1..5, got {score}")
    return (score - 1) * 25.0


@dataclass
class CriterionScore:
    key: str
    name: str
    weight: float
    score: int
    percent: float
    passed: bool
    mandatory: bool


@dataclass
class ScoreResult:
    overall: float
    passed: bool
    criteria: list[CriterionScore]
    reasons: list[str] = field(default_factory=list)


def compute_score(criteria_cfg: list[dict], scores: dict[str, int], overall_threshold: float,
                  has_violation: bool) -> ScoreResult:
    missing = [c["key"] for c in criteria_cfg if c["key"] not in scores]
    if missing:
        raise ValueError(f"missing scores for criteria: {missing}")
    rows = []
    for c in criteria_cfg:
        pct = to_percent(scores[c["key"]])
        rows.append(CriterionScore(c["key"], c["name"], float(c["weight"]), scores[c["key"]], pct,
                                   pct >= float(c.get("pass_threshold", 50)), bool(c.get("mandatory"))))
    total_weight = sum(r.weight for r in rows)
    overall = round(sum(r.weight * r.percent for r in rows) / total_weight, 1)

    reasons = []
    if overall < overall_threshold:
        reasons.append(f"overall score {overall} is below threshold {overall_threshold:g}")
    reasons += [f"mandatory criterion '{r.name}' failed ({r.percent:g} < threshold)" for r in rows if r.mandatory and not r.passed]
    if has_violation:
        reasons.append("potential policy violation found")
    return ScoreResult(overall=overall, passed=not reasons, criteria=rows, reasons=reasons)
