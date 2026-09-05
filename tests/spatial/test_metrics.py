"""T02 metrics tests: full yaw error, folding artifact, Wilson intervals,
exact McNemar, seed-clustered bootstrap."""

from __future__ import annotations

import math

import pytest

from spatial.metrics import (
    bootstrap_cluster_rate_ci,
    classify_reliable,
    exact_mcnemar_p,
    fold_yaw_error_deg,
    full_yaw_error_deg,
    wilson_interval,
)


class TestFullYawError:
    def test_zero(self):
        assert full_yaw_error_deg(0.0, 0.0) == 0.0

    def test_five_deg(self):
        assert full_yaw_error_deg(math.radians(5), 0.0) == pytest.approx(5.0)

    def test_six_deg(self):
        assert full_yaw_error_deg(math.radians(6), 0.0) == pytest.approx(6.0)

    def test_179_deg(self):
        assert full_yaw_error_deg(math.radians(179), 0.0) == pytest.approx(179.0)

    def test_180_never_folds_to_zero(self):
        assert full_yaw_error_deg(math.pi, 0.0) == pytest.approx(180.0)
        assert full_yaw_error_deg(-math.pi, 0.0) == pytest.approx(180.0)

    def test_wrap_200_is_160(self):
        assert full_yaw_error_deg(math.radians(200), 0.0) == pytest.approx(160.0)

    def test_negative_input(self):
        assert full_yaw_error_deg(math.radians(-5), 0.0) == pytest.approx(5.0)

    def test_symmetric(self):
        a = full_yaw_error_deg(math.radians(30), math.radians(10))
        b = full_yaw_error_deg(math.radians(10), math.radians(30))
        assert a == pytest.approx(b) == pytest.approx(20.0)


class TestFoldingArtifact:
    def test_179_folds_to_1(self):
        assert fold_yaw_error_deg(179.0) == pytest.approx(1.0)

    def test_180_folds_to_0_documenting_the_artifact(self):
        assert fold_yaw_error_deg(180.0) == 0.0

    def test_small_values_unchanged(self):
        assert fold_yaw_error_deg(45.0) == 45.0
        assert fold_yaw_error_deg(90.0) == 90.0


class TestWilson:
    def test_n_zero_is_unknown(self):
        assert wilson_interval(0, 0) is None

    def test_known_zero_of_one(self):
        lo, hi = wilson_interval(0, 1)
        assert lo == 0.0
        assert hi == pytest.approx(0.7934, abs=1e-3)

    def test_known_one_of_one(self):
        lo, hi = wilson_interval(1, 1)
        assert hi == 1.0
        assert lo == pytest.approx(0.2065, abs=1e-3)

    def test_known_zero_of_ten(self):
        lo, hi = wilson_interval(0, 10)
        assert lo == 0.0
        assert hi == pytest.approx(0.2775, abs=1e-3)

    def test_bounds_contain_point_estimate(self):
        for k, n in ((7, 20), (81, 99), (1, 3), (0, 5), (5, 5)):
            lo, hi = wilson_interval(k, n)
            assert 0.0 <= lo <= k / n <= hi <= 1.0

    def test_out_of_range_rejected(self):
        with pytest.raises(ValueError):
            wilson_interval(3, 2)


class TestMcNemar:
    def test_no_discordant_pairs(self):
        assert exact_mcnemar_p(0, 0) == 1.0

    def test_perfectly_balanced(self):
        assert exact_mcnemar_p(10, 10) == 1.0

    def test_historical_a2_diffusion_value(self):
        assert exact_mcnemar_p(15, 10) == pytest.approx(0.42435622215270996)

    def test_five_vs_zero(self):
        assert exact_mcnemar_p(5, 0) == pytest.approx(2 * 0.5 ** 5)

    def test_single_discordant_capped_at_one(self):
        assert exact_mcnemar_p(1, 0) == 1.0


class TestClassifyReliable:
    def test_perfect_small_sample_reliable(self):
        # Wilson(20, 20) lower bound ~0.839 >= 0.8
        assert classify_reliable(20, 20, 0.8) == "evidence_reliable"

    def test_one_of_twenty_below_threshold(self):
        assert classify_reliable(1, 20, 0.8) == "evidence_below_threshold"

    def test_midpoint_uncertain(self):
        # Wilson(16, 20) ~ (0.584, 0.919): straddles tau
        assert classify_reliable(16, 20, 0.8) == "uncertain"

    def test_empty_is_unknown_never_zero_or_hundred(self):
        assert classify_reliable(0, 0, 0.8) == "unknown"


class TestClusterBootstrap:
    def test_point_estimate_uses_cluster_pools(self):
        # clusters: A(2 successes/2), B(0/4) -> pooled rate 2/6, NOT mean of (1.0, 0.0)
        ids = ["A", "A", "B", "B", "B", "B"]
        succ = [1, 1, 0, 0, 0, 0]
        r = bootstrap_cluster_rate_ci(ids, succ, n_resamples=100, seed=73001)
        assert r["n_clusters"] == 2
        assert r["mean"] == pytest.approx(2 / 6)

    def test_deterministic_given_seed(self):
        ids = [f"s{i}" for i in range(10)]
        succ = [1, 1, 1, 1, 1, 0, 0, 0, 0, 1]
        r1 = bootstrap_cluster_rate_ci(ids, succ, 200, seed=73001)
        r2 = bootstrap_cluster_rate_ci(ids, succ, 200, seed=73001)
        assert r1 == r2

    def test_empty_is_unknown(self):
        r = bootstrap_cluster_rate_ci([], [], 100, seed=1)
        assert r["n_clusters"] == 0 and r["mean"] is None

    def test_ci_within_unit_interval(self):
        ids = [f"s{i}" for i in range(12)]
        succ = [1 if i % 3 else 0 for i in range(12)]
        r = bootstrap_cluster_rate_ci(ids, succ, 500, seed=73001)
        assert 0.0 <= r["ci_low"] <= r["mean"] <= r["ci_high"] <= 1.0
