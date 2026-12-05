import pytest

from app.llm.prompts import DEFAULT_CRITERIA
from app.services.scoring import compute_score, to_percent

ALL_FIVE = {c["key"]: 5 for c in DEFAULT_CRITERIA}


def test_percent_mapping():
    assert [to_percent(s) for s in (1, 2, 3, 4, 5)] == [0, 25, 50, 75, 100]
    with pytest.raises(ValueError):
        to_percent(6)


def test_weighted_average_is_exact():
    scores = {"response_accuracy": 4, "policy_compliance": 5, "communication_quality": 3,
              "problem_resolution": 2, "knowledge_grounding": 1}
    r = compute_score(DEFAULT_CRITERIA, scores, 70, has_violation=False)
    # 0.25*75 + 0.30*100 + 0.15*50 + 0.20*25 + 0.10*0 = 61.25
    assert r.overall == round(61.25, 1)
    assert not r.passed and "below threshold" in r.reasons[0]


def test_same_input_same_output():
    runs = {compute_score(DEFAULT_CRITERIA, ALL_FIVE, 70, False).overall for _ in range(50)}
    assert runs == {100.0}


def test_weights_need_not_sum_to_one():
    crit = [{**c, "weight": c["weight"] * 10} for c in DEFAULT_CRITERIA]
    a = compute_score(DEFAULT_CRITERIA, {**ALL_FIVE, "communication_quality": 2}, 70, False)
    b = compute_score(crit, {**ALL_FIVE, "communication_quality": 2}, 70, False)
    assert a.overall == b.overall


def test_mandatory_criterion_fails_overall_even_with_high_average():
    scores = {**ALL_FIVE, "policy_compliance": 3}  # 50 < mandatory threshold 75
    r = compute_score(DEFAULT_CRITERIA, scores, 70, False)
    assert r.overall == 85.0 and not r.passed
    assert any("mandatory" in x for x in r.reasons)


def test_violation_fails_even_with_perfect_scores():
    r = compute_score(DEFAULT_CRITERIA, ALL_FIVE, 70, has_violation=True)
    assert r.overall == 100 and not r.passed


def test_missing_criterion_rejected():
    with pytest.raises(ValueError):
        compute_score(DEFAULT_CRITERIA, {"response_accuracy": 5}, 70, False)
