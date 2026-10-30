"""Checks for the scorer arithmetic and the dev/test split (no data files; all frames made up)."""
import math

import pandas as pd

from build_study_set import assign_split
from score import field_metrics, versus_product

NAN = math.nan


def s(values: list) -> pd.Series:
    return pd.Series(values, dtype=float)


def test_split_is_fixed_per_company():
    # sha256 prefixes pinned: 03210205 -> cb36f3f9 (49, dev); 10000020 -> 80c07493 (3, test)
    assert assign_split("03210205") == "dev" and assign_split("10000020") == "test"
    assert assign_split("10000022") == "test" and assign_split("00044259") == "dev"
    share = sum(assign_split(f"{i:08d}") == "test" for i in range(10_000)) / 10_000
    assert 0.18 < share < 0.22


def test_money_metrics():
    truth = s([100, 100, 1000, 500, NAN, 200, 50])
    ours = s([101, 100.5, 1009, -500, 7, NAN, 60])
    # rows: within 1 / within 1 / near (0.9%) / sign error / no truth / missed / wrong
    m = field_metrics(ours, truth, employees=False)
    assert m["n_truth"] == 6 and m["n_filled"] == 5 and m["coverage"] == round(5 / 6, 4)
    assert m["n_exact"] == 2 and m["n_near"] == 3 and m["n_sign_error"] == 1
    assert m["match_rate_filled"] == 0.4


def test_zero_truth_is_not_a_sign_error():
    m = field_metrics(s([0, -0.5]), s([0, 0]), employees=False)
    assert m["n_exact"] == 2 and m["n_sign_error"] == 0


def test_employee_rounding():
    m = field_metrics(s([4.4, 4.5, 3]), s([4, 4, 3.5]), employees=True)
    assert m["n_exact"] == 1  # 4.4 -> 4 matches; 4.5 -> 5 does not; 3 vs 3.5 -> 4 does not


def test_empty_truth_gives_nan_rates():
    m = field_metrics(s([1, 2]), s([NAN, NAN]), employees=False)
    assert m["n_truth"] == 0 and math.isnan(m["coverage"]) and math.isnan(m["match_rate_filled"])


def test_versus_product():
    ours = s([10, 10, 10, 10, 10, NAN])
    cur = s([NAN, 10, 20, 20, 20, 5])
    truth = s([10, NAN, 10, 20, 30, 5])
    v = versus_product(ours, cur, truth, employees=False)
    assert v["n_product_blank_we_fill"] == 1 and v["n_blank_fill_with_truth"] == 1 and v["n_blank_fill_correct"] == 1
    assert v["n_disagree"] == 3 and v["n_disagree_with_truth"] == 3
    assert (v["n_ours_right"], v["n_product_right"], v["n_neither_right"]) == (1, 1, 1)
